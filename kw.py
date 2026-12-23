"""KW - read a dedicated Feishu mail table, optionally publish to Notion."""
import argparse
import datetime as dt
import json
import os
import re
import time
import unicodedata
from urllib.error import HTTPError
import urllib.parse as url
import urllib.request as http
import masteros_mail_core as core

def env(key):
    return os.environ[key].strip() or missing(key)

def missing(key):
    raise ValueError(key)

def request(endpoint, data=None, token=None, method=None):
    headers = {'Content-Type':'application/json'}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    if endpoint.startswith('https://api.notion.com/'):
        headers['Notion-Version'] = '2025-09-03'
    body = None if data is None else json.dumps(data).encode()
    for attempt in range(4):
        try:
            with http.urlopen(http.Request(endpoint, body, headers, method=method), timeout=30) as r:
                result = json.load(r)
            break
        except HTTPError as exc:
            # 429 means the call was not processed, so even a create is safe to repeat.
            if exc.code != 429 or attempt == 3:
                raise
            try:
                delay = float(exc.headers.get('Retry-After') or 5)
            except (AttributeError, ValueError):
                delay = 5
            time.sleep(min(delay, 60))
    if result.get('code',0):
        raise RuntimeError('Feishu request failed')
    return result

def feishu():
    base = 'https://open.feishu.cn/open-apis/'
    token = request(base+'auth/v3/tenant_access_token/internal', dict(
        app_id=env('FEISHU_APP_ID'), app_secret=env('FEISHU_APP_SECRET')))['tenant_access_token']
    path = base+'bitable/v1/apps/'+env('FEISHU_BASE_TOKEN')+'/tables/'+env('FEISHU_TABLE_ID')+'/records'
    params = {'page_size':500,'field_names':json.dumps(list(FIELDS))}
    while True:
        page = request(path+'?'+url.urlencode(params), token=token)['data']
        for item in page.get('items') or []:
            yield item['fields']
        if not page.get('has_more'):
            return
        params['page_token'] = page['page_token']

FIELDS = {'Mail Key':'ingest_key','Direction':'direction','Received At':'received_at',
          'From':'from_email','To':'recipient_to','CC':'cc','Subject':'subject',
          'Message ID':'message_id','In Reply To':'in_reply_to'}

def normalize(row):
    def plain(v):
        if isinstance(v,list):
            return ''.join(x['text'] for x in v)
        return str(v or '')
    m = {v:plain(row.get(k)) for k,v in FIELDS.items()}
    m["references"] = plain(row.get("References"))
    m['direction'] = m['direction'].upper()
    m['imap_uid'] = m['ingest_key']
    if isinstance(row.get('Received At'),(int,float)):
        m['received_at'] = dt.datetime.fromtimestamp(row['Received At']/1000,core.UTC).isoformat()
    if not m['ingest_key'] or not core.when(m['received_at']) or m['direction'] not in ('INBOUND','OUTBOUND'):
        raise ValueError('Invalid mail metadata')
    ids = core.project_ids(m['subject'])
    m.update(amea_numbers=ids['AMEA'],h_project_numbers=ids['H Project'])
    return m

# Notification templates, anchored at the start so that a customer reply quoting
# one ("RE: ... Fw:Action Required ...") stays in the review queue.
AUTO_SUBJECT = re.compile(r"""\s*(?:
    \u2757\ufe0f?\s*(?:Action\ Required:|Notice:|Final\ Report\ Ready)
  | (?:SIF\ (?:Received|Approved)|Sample\ Received)\s*[\u2013-]
  | Dashboard\ refreshed\ \(
  | Account\ (?:Approved|Rejected)\s*$
  | Document\ Approved\ Reminder: | For\ Approval\ Quotation\ alert | Print\ Expense\ Claim\ Docs
  | Delivery\ failure\s*$ | Delivery\ Status\ Notification | Failure\ Notice: | Undeliverable(?:\ Mail)?:
  | Mail\ delivery\ failed | Returned\ mail: | \u90ae\u4ef6\u672a\u80fd\u53d1\u9001\u6210\u529f | 메시지가\ 반송되었습니다
  | Out\ of\ office\b | Automatic\ reply: | 자동\ 회신: | \u81ea\u52a8\u56de\u590d
)""", re.I | re.X)
AUTO_SENDERS = frozenset(('css@novogene-amea.com',))
AUTO_MAILBOXES = frozenset(('mailer-daemon', 'postmaster'))


def automatic(message):
    """True for system notifications, bounces and out-of-office mail that need no reply."""
    senders = core.addresses(message['from_email'])
    return bool(AUTO_SUBJECT.match(message['subject']) or senders & AUTO_SENDERS
                or any(a.split('@')[0] in AUTO_MAILBOXES for a in senders))


def text(value):
    # Notion trims and drops invisible characters, so store what it will echo back.
    value = ''.join(c for c in unicodedata.normalize('NFC',str(value or ''))
                    if c.isspace() or unicodedata.category(c) not in ('Cc','Cf','Cs'))
    return ' '.join(value.split())[:1900]


def kst(value):
    return core.when(value).astimezone(core.KST).replace(second=0,microsecond=0).isoformat()


# Status options and order of '1. On-going Projects' on the Customer Target page.
PROGRESSION = ('Quot Issued','SIF Requested','PO received','SIF Received','SIF Approved',
               'Sample Sent','Date release','State Confirm','Payment completed')
STATUSES = ('Quot Issued','SIF Requested','SIF Received','SIF Approved','PO received','Sample Sent',
            'Date release','State Confirm','CSS만료','Close','Hold','Payment completed')
# CSS notification -> status. The first match wins, so statements precede reports.
STAGES = tuple((re.compile(p,re.I),label) for p,label in (
    (r'Statement (?:Ready For Confirmation|Confirmed)|Revised Statement', 'State Confirm'),
    (r'Data Ready to Download|Final Report Ready|Data Deletion', 'Date release'),
    (r'Sample Received|Sample QC|Library Prep', 'Sample Sent'),
    (r'SIF Approved', 'SIF Approved'),
    (r'SIF Received|Please Revise SIF', 'SIF Received'),
    (r'Submit Sample Information Form', 'SIF Requested'),
    (r'Contract Ready', 'Quot Issued')))
SERVICES = tuple((re.compile(p,re.I),label) for p,label in (
    (r'sc\s*RNA|single[\s-]*cell|10x|Flex', 'scRNA-seq'), (r'olink', 'Olink Reveal'),
    (r'\bPMP\b', 'PMP'), (r'shotgun', 'Shotgun'),
    (r'deep\s*-?\s*DIA|\bDIA\b|\bTMT\b|proteom', 'Proteomics'), (r'metabolom', 'Untar Metabolomics'),
    (r'small\s*-?\s*RNA', 'small RNA-seq'), (r'total\s*-?\s*RNA', 'Total RNA-seq'),
    (r'm\s*RNA\s*-?\s*seq', 'mRNA-seq'), (r'iso\s*-?\s*seq', 'Iso-seq'), (r'amplicon|16S', 'Amplicon seq'),
    (r'chip\s*-?\s*seq|cut\s*&?\s*(?:run|tag)|\bRIP', 'Epigenomics'),
    (r'pac\s*bio', 'WGS(PacBio)'), (r'\bm?WGS\b|whole\s*genome', 'WGS'), (r'\bWES\b', 'WES'), (r'\bRRBS\b', 'RRBS')))
QUOTE = re.compile(r'(Korea-.*?(AMEA\d{7,}(?:-\d{1,3})?))(?!\d)', re.I)


def ongoing(messages, own):
    """AMEA -> project fields, from CSS notifications sent to this mailbox only."""
    result, started = {}, {}
    for m in sorted(messages,key=lambda m:core.when(m['received_at'])):
        if (m['direction']!='INBOUND' or not core.addresses(m['from_email']) & AUTO_SENDERS
                or not (core.addresses(m['recipient_to'])|core.addresses(m['cc'])) & core.addresses(own)):
            continue
        subject = text(m['subject'])
        quote = QUOTE.search(subject)
        head = subject[:quote.start()] if quote else ''
        status = next((label for pattern,label in STAGES if pattern.search(head)),None)
        if not status:
            continue
        name, amea = quote.group(1), quote.group(2).upper()
        at = kst(m['received_at'])
        row = result.setdefault(amea,{'프로젝트명':name,'시작':opened(amea) or at[:10],'진행 상태':status})
        if status == 'Quot Issued' and amea not in started:
            row['시작'] = started[amea] = at[:10]
        row['진행 상태'] = max(row['진행 상태'],status,key=PROGRESSION.index)
        row['최근 알림'] = re.split(r'\s+[\u2013-]\s',re.sub(r'^\W+|^(?:Action Required|Notice):\s*','',
            re.sub(r'^\W+','',head)))[0]
        row['최근 메일'] = at
        # Korea-<institution>-<samples...>-<customer>-AMEA...
        parts = [p.strip() for p in name[:quote.start(2)-quote.start(1)].strip('-').split('-')]
        if len(parts) > 2:
            row['소속 기관'] = parts[1].replace(',',' ')[:100]
            if re.fullmatch(r'[A-Za-z. ]{4,}',parts[-1]) and parts[-1].upper() not in ('WOBI','NOVAXPLUS'):
                row['고객명'] = parts[-1]
        service = next((label for pattern,label in SERVICES if pattern.search(name)),None)
        if service:
            row['Service'] = service
    return result


def opened(amea):
    """The date inside AMEAyyyymmddNN."""
    try:
        return dt.datetime.strptime(amea[4:12],'%Y%m%d').date().isoformat()
    except ValueError:
        return None


def keep_edits(source, rows):
    """Only fill blanks and move the status forward; anything typed by a person stays."""
    index = snapshot(source,PROJECT_NO)
    result = {}
    for key, fields in rows.items():
        fields = dict(fields)
        stored = index[key]['properties'] if key in index else {}
        for name in ('프로젝트명','시작','소속 기관','고객명','Service'):
            if name in fields and (stored.get(name) or {}).get(kind(name)):
                del fields[name]
        current = ((stored.get('진행 상태') or {}).get('select') or {}).get('name')
        if current and (current not in PROGRESSION
                        or PROGRESSION.index(current) >= PROGRESSION.index(fields['진행 상태'])):
            del fields['진행 상태']
        result[key] = fields
    return result


def plan(rows, own):
    messages = [normalize(row) for row in rows if row.get('Mail Key') != '__QQ_FEISHU_SMOKE_V1__']
    if {m['direction'] for m in messages} != {'INBOUND','OUTBOUND'}:
        raise ValueError('Need inbound and outbound')
    projects = {}
    for m in sorted(messages,key=lambda m:core.when(m['received_at'])):
        ids = [s for group in (m['amea_numbers'],m['h_project_numbers']) for s in group.split(', ') if s]
        if len(ids)==1:
            projects[ids[0].upper()] = {'LastMail':kst(m['received_at']), 'Subject':m['subject']}
    results, stats = core.analyze(
        [m for m in messages if m['direction']=='OUTBOUND' or not automatic(m)],own_address=own)
    if stats['TRUNCATED']:
        raise ValueError('Candidate cap exceeded')
    received = {m['ingest_key']:kst(m['received_at']) for m in messages}
    queue = {}
    for values in results:
        r = dict(zip(core.HEAD,values))
        key = r['Canonical Ingest Key']
        queue[key] = {'제목':r['Subject / Thread'],'보낸 사람':r['Customer Email'],'받은 시각':received[key],
            '대기(일)':r['Waiting Days'],'프로젝트':r['Project IDs'],'받는 사람':r['To']}
    return projects,queue,ongoing(messages,own)

def notion(path,data=None,method=None):
    time.sleep(0.36)
    return request('https://api.notion.com/v1/'+path,data,env('NOTION_TOKEN'),method)

# Column types that are not plain text.
TYPES = {'LastMail':'date', '받은 시각':'date', '대기(일)':'number', '제목':'title',
         '프로젝트명':'title', '시작':'date', '최근 메일':'date',
         '진행 상태':'select', '소속 기관':'select', 'Service':'select'}
PROJECT_KEY, REVIEW_KEY, PROJECT_NO = 'Key', '키', 'AMEA No.'


def kind(name):
    return TYPES.get(name,'rich_text')


def plain(stored):
    return ''.join(t['plain_text'] for t in stored.get(stored.get('type','')) or stored.get('title')
                   or stored.get('rich_text') or [])


def snapshot(source, key_name=PROJECT_KEY):
    index = {}
    query = {}
    while True:
        page = notion('data_sources/'+source+'/query',query)
        for row in page['results']:
            key = plain(row['properties'][key_name])
            if not key or key in index:
                raise ValueError('Notion key invalid')
            index[key] = row
        if not page['has_more']:
            break
        query['start_cursor'] = page['next_cursor']
    return index


def prop(name, value):
    if kind(name) == 'date':
        return {'date':{'start':value}}
    if kind(name) == 'number':
        return {'number':value}
    if kind(name) == 'select':
        return {'select':{'name':value}}
    return {kind(name):[{'text':{'content':text(value)}}]}


def same(stored, name, value):
    if kind(name) == 'date':
        start = (stored.get('date') or {}).get('start')
        return bool(start) and core.when(start) == core.when(value)
    if kind(name) == 'number':
        return stored.get('number') == value
    if kind(name) == 'select':
        # Notion reuses an existing option whose name differs only in case.
        return ((stored.get('select') or {}).get('name') or '').casefold() == value.casefold()
    return text(plain(stored)) == text(value)


def matches(row, fields):
    return all(same(row['properties'][k],k,v) for k,v in fields.items())


def verify(source, rows, label, key_name=PROJECT_KEY):
    # A query can lag behind the last writes, so read again before failing.
    for delay in (0,5,15):
        time.sleep(delay)
        index = snapshot(source,key_name)
        missing = len(rows.keys() - index.keys())
        shared = rows.keys() & index.keys()
        different = sum(not matches(index[k],rows[k]) for k in shared)
        if not missing and not different:
            break
    print('READBACK',label,'planned',len(rows),'stored',len(index),'missing',missing,
          'different',different,'duplicates',0,'extra',len(index.keys()-rows.keys()),flush=True)
    if missing or different:
        fields = sorted({n for k in shared for n,v in rows[k].items()
                         if not same(index[k]['properties'][n],n,v)})
        print('READBACK fields',','.join(fields) or '-',flush=True)
        raise ValueError('Readback mismatch')


def sync(source, rows, key_name=PROJECT_KEY):
    index = snapshot(source,key_name)
    created = updated = skipped = 0
    for key, fields in rows.items():
        if len(key)>1900:
            raise ValueError('Key too long')
        props = {k:prop(k,v) for k,v in fields.items()}
        if key in index:
            current = index[key]
            if fields.keys() <= current['properties'].keys() and matches(current, fields):
                skipped += 1
                continue
            notion('pages/'+current['id'],{'properties':props},'PATCH')
            updated += 1
        else:
            props[key_name] = {'title' if key_name==PROJECT_KEY else 'rich_text':[{'text':{'content':key}}]}
            notion('pages',{'parent':{'type':'data_source_id','data_source_id':source},'properties':props})
            created += 1
    print('SYNC created', created, 'updated',updated,'unchanged',skipped,flush=True)


def retire(source, rows):
    """Trash mail that left the list: answered, followed by a newer mail, or too old."""
    index = snapshot(source,REVIEW_KEY)
    gone = [row['id'] for key,row in index.items() if key not in rows]
    # A sudden large drop means a wrong read rather than many replies at once.
    if len(gone) > max(10, len(index)//2):
        raise ValueError('Too many rows to retire')
    for page in gone:
        notion('pages/'+page,{'in_trash':True},'PATCH')
    print('RETIRED',len(gone),flush=True)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--apply',action='store_true')
    args = parser.parse_args()
    core.INTERNAL_DOMAINS = frozenset(x.strip().lower() for x in env('INTERNAL_DOMAINS').split(','))
    projects,queue,_ = plan(feishu(),env('OWN_ADDRESS'))
    print('Projects:',len(projects),'Review candidates:',len(queue))
    if args.apply:
        a,b = env('PROJECT_SOURCE_ID'),env('REVIEW_SOURCE_ID')
        if a==b:
            raise ValueError('Separate sources required')
        sync(a,projects)
        sync(b,queue,REVIEW_KEY)

if __name__=='__main__':
    main()
