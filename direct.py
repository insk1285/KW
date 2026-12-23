"""Feishu Mail -> two KW databases under an existing Notion page."""
import base64
import datetime as dt
import hashlib
import imaplib
import os
import re
import ssl
import time
from urllib.error import HTTPError
import uuid
from email.parser import BytesHeaderParser, BytesParser
from email.policy import default
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
import kw

HEADERS = ('From','To','Cc','Subject','Date','Message-ID','In-Reply-To','References')
SCHEMA = {'KW Projects': ('LastMail','Subject'),
          # Same columns as '5. 미회신 메일' on the Customer Target page.
          'KW 미회신 메일': ('제목','보낸 사람','받은 시각','대기(일)','프로젝트','받는 사람','본문 미리보기','키'),
          # Same columns as '1. On-going Projects', filled from CSS notifications.
          'KW 진행 중 프로젝트': ('프로젝트명','AMEA No.','진행 상태','시작','소속 기관','고객명','Service',
                            '최근 알림','최근 메일')}
LABELS = ('projects','review','ongoing')
KEYS = (kw.PROJECT_KEY, kw.REVIEW_KEY, kw.PROJECT_NO)
# Columns people fill in; the sync never writes them.
OWNER = {'KW Projects': {'Owner':{'rich_text':{}}, 'Notes':{'rich_text':{}},
             'Status':{'select':{'options':[{'name':n} for n in ('진행 중','보류','완료')]}}},
         'KW 미회신 메일': {'답장 스킵':{'checkbox':{}}, '회신 예정':{'checkbox':{}},
             '수신':{'formula':{'expression':
                 'if(empty(prop("받은 시각")), "", formatDate(prop("받은 시각"), "YY.MM.DD HH:mm"))'}}},
         'KW 진행 중 프로젝트': {'Hold':{'checkbox':{}}, 'USD':{'number':{'format':'number_with_commas'}},
             'PO received':{'date':{}}, 'PO sent':{'checkbox':{}}, 'Sample Pickup':{'date':{}},
             'Forecast':{'checkbox':{}}, '진행 상황':{'rich_text':{}}}}

class MailError(ValueError):
    """Failure whose text is a fixed label, so it is safe to log."""


def stage(name):
    print('STAGE', name, flush=True)


class MailConnection(imaplib.IMAP4_SSL):
    def open(self, host='', port=imaplib.IMAP4_SSL_PORT, timeout=None):
        stage('IMAP_CONNECT_TLS')
        super().open(host, port, timeout)
        stage('IMAP_GREETING_CAPABILITY')


def reason(exc):
    # Never log provider text, which may contain credentials, addresses or mail.
    if isinstance(exc, HTTPError):
        return f'HTTP_{exc.code}'
    if isinstance(exc, MailError):
        return str(exc)
    if isinstance(exc, imaplib.IMAP4.abort):
        msg = str(exc).lower()
        for marker, label in [('eof','EOF'),('reset','RESET'),('bye','BYE'),
                              ('unexpected response','PROTOCOL'),('closed','CLOSED')]:
            if marker in msg:
                return 'IMAP_ABORT_' + label
        return 'IMAP_ABORT'
    if isinstance(exc, imaplib.IMAP4.error):
        return 'IMAP_COMMAND_ERROR'
    return type(exc).__name__


def sent_folder(im):
    status, lines = im.list()
    if status != 'OK':
        raise ValueError('folder list')
    flagged, names = [], []
    for line in lines:
        match = re.fullmatch(rb'\(([^)]*)\) (?:NIL|"[^"]*") (.+)', line or b'')
        if not match:
            continue
        flags, name = match.groups()
        if b'\\sent' in flags.lower().split():
            flagged.append(name)
        elif name.strip(b'"').lower() in (b'sent', b'sent items', b'sent messages', b'&xfjt0zab-'):
            names.append(name)
    folder, = flagged or names
    return folder

def sent_at(msg, envelope):
    """The Date header, or the server's arrival time when that header is unusable."""
    try:
        date = parsedate_to_datetime(str(msg['Date']))
    except (TypeError, ValueError):
        arrived = imaplib.Internaldate2tuple(envelope)
        if not arrived:
            raise MailError('MAIL_DATE_UNREADABLE') from None
        date = dt.datetime.fromtimestamp(time.mktime(arrived), dt.timezone.utc)
    return date if date.tzinfo else date.replace(tzinfo=dt.timezone.utc)


def fetch_headers(im, pending):
    """Yield every requested mail once, asking again for any the server left out."""
    for delay in (0, 5, 20):
        time.sleep(delay)
        status, parts = im.uid('FETCH', b','.join(sorted(pending)),
            '(UID INTERNALDATE BODY.PEEK[HEADER.FIELDS ('+' '.join(HEADERS)+')])')
        for part in parts if status == 'OK' else ():
            if not isinstance(part, tuple):
                continue
            uid = re.search(rb'\bUID (\d+)\b', part[0]).group(1)
            if uid in pending:
                pending.remove(uid)
                msg = BytesHeaderParser(policy=default).parsebytes(part[1])
                yield uid, msg, sent_at(msg, part[0])
        if not pending:
            return
    # Mail moved or deleted while we were reading is simply no longer there.
    status, data = im.uid('SEARCH', None, 'UID', b','.join(sorted(pending)))
    if status != 'OK' or (data[0] or b'').split():
        raise MailError('MAIL_FETCH_INCOMPLETE')


def read_folder(im, folder, direction, owner, since):
    stage(direction + "_SELECT")
    if im.select(folder, readonly=True)[0] != 'OK':
        raise ValueError('select')
    stage(direction + "_UIDVALIDITY")
    validity = im.response('UIDVALIDITY')[1][0]
    if not validity or not validity.isdigit():
        raise ValueError('uid validity')
    stage(direction + '_SEARCH')
    status, data = im.uid('SEARCH', None, 'SINCE', since)
    if status != 'OK':
        raise ValueError('search')
    uids = data[0].split()
    stage(direction + "_HEADER_FETCH")
    for start in range(0, len(uids), 40):
        for uid, msg, date in fetch_headers(im, set(uids[start:start+40])):
            identity = b'|'.join([owner.lower().encode(),folder,validity,uid])
            yield {'Mail Key':hashlib.sha256(identity).hexdigest(), 'Direction':direction,
                   'UID':uid, 'UIDVALIDITY':validity,
                   'Received At':date.isoformat(), 'From':str(msg.get('From','')),
                   'To':str(msg.get('To','')), 'CC':str(msg.get('Cc','')),
                   'Subject':str(msg.get('Subject','')), 'Message ID':str(msg.get('Message-ID','')),
                   'In Reply To':str(msg.get('In-Reply-To','')), 'References':str(msg.get('References',''))}

BODY_BYTES = 200_000  # enough for the first text part; attachments follow it
PREVIEW = 200


class HTMLText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts, self.hidden = [], 0

    def handle_starttag(self, tag, attrs):
        self.hidden += tag in ('style','script','title')
        self.parts.append(' ' if tag in ('br','p','div','td','tr','li') else '')

    def handle_endtag(self, tag):
        if tag in ('style','script','title') and self.hidden:
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def part_text(part):
    if str(part.get('Content-Transfer-Encoding','')).strip().lower() == 'base64':
        # The download is cut at BODY_BYTES, so drop an incomplete last group.
        raw = re.sub(r'[^A-Za-z0-9+/]','',str(part.get_payload()))
        raw = raw[:-1] if len(raw)%4 == 1 else raw
        data = base64.b64decode(raw + '='*(-len(raw)%4))
    else:
        data = part.get_payload(decode=True) or b''
    try:
        return data.decode(part.get_content_charset() or 'utf-8','replace')
    except LookupError:
        return data.decode('utf-8','replace')


def preview(raw):
    """First 200 characters of the message text, preferring the plain text part."""
    message = BytesParser(policy=default).parsebytes(raw)
    parts = [p for p in message.walk() if not p.is_multipart() and p.get_content_disposition()!='attachment']
    for wanted in ('text/plain','text/html'):
        for part in parts:
            if part.get_content_type() != wanted:
                continue
            body = part_text(part)
            if wanted == 'text/html':
                parser = HTMLText()
                parser.feed(body)
                body = ''.join(parser.parts)
            body = kw.text(body[:20000])
            if body:
                return body if len(body) <= PREVIEW else body[:PREVIEW-1].rstrip()+'…'
    return ''


def add_previews(owner, messages, queue):
    """Read the start of each listed mail (never marking it read) and keep 200 characters."""
    wanted = {m['UID']:m for m in messages if m['Mail Key'] in queue}
    with MailConnection('imap.feishu.cn', 993, ssl_context=ssl.create_default_context(), timeout=45) as im:
        im.login(owner, kw.env('FEISHU_MAIL_APP_PASSWORD'))
        stage('BODY_PREVIEW')
        if im.select(b'INBOX', readonly=True)[0] != 'OK':
            raise ValueError('select')
        validity = im.response('UIDVALIDITY')[1][0]
        for uid, message in wanted.items():
            if message['UIDVALIDITY'] != validity:
                raise ValueError('uid validity')
            raw = b''  # a mail the server will not return is listed without a preview
            for delay in (0, 5):
                time.sleep(delay)
                status, parts = im.uid('FETCH', uid, f'(UID BODY.PEEK[]<0.{BODY_BYTES}>)')
                raw = next((p[1] for p in parts if status == 'OK' and isinstance(p,tuple)
                            and re.search(rb'\bUID '+uid+rb'\b',p[0])), b'')
                if raw:
                    break
            queue[message['Mail Key']]['본문 미리보기'] = preview(raw)
    print('PREVIEWS',sum(bool(r['본문 미리보기']) for r in queue.values()),'of',len(queue),flush=True)


def collect(owner):
    since = (dt.datetime.now(kw.core.UTC)-dt.timedelta(days=61)).strftime('%d-%b-%Y')
    with MailConnection('imap.feishu.cn', 993, ssl_context=ssl.create_default_context(), timeout=45) as im:
        stage("IMAP_LOGIN")
        im.login(owner, kw.env('FEISHU_MAIL_APP_PASSWORD'))
        stage("IMAP_FOLDER_LIST")
        sent = sent_folder(im)
        for folder, direction in [(b'INBOX','INBOUND'),(sent,'OUTBOUND')]:
            yield from read_folder(im,folder,direction,owner,since)
            print("PASS",direction,flush=True)
        stage("IMAP_LOGOUT")

KW_PAGE = '43fb22ddcef98085a8a9f4bd696f0a23'


def destination(profile, page):
    profile = profile.upper()
    if not re.fullmatch(r'[A-Z][A-Z0-9_]{0,31}', profile):
        raise ValueError('Invalid staff code')
    if profile == 'KW':
        if page and uuid.UUID(page).hex != KW_PAGE:
            raise ValueError('KW page mismatch')
        return profile, KW_PAGE
    parent = uuid.UUID(page).hex
    if parent == KW_PAGE:
        raise ValueError('Reserved KW page')
    return profile, parent


def schema_for(profile):
    return {name.replace('KW ', profile+' ', 1): fields for name, fields in SCHEMA.items()}


def owner_columns(title, profile):
    return OWNER[title.replace(profile+' ','KW ',1)]


def columns(title, profile):
    result = {k:{kw.kind(k):{}} for k in schema_for(profile)[title]}
    result.update(owner_columns(title,profile))
    if '진행 상태' in result:
        result['진행 상태'] = {'select':{'options':[{'name':n} for n in kw.STATUSES]}}
    if not any('title' in v for v in result.values()):
        result['Key'] = {'title':{}}
    return result


def upgrade(source, title, props, profile):
    """Convert the text LastMail and Status columns made by the first version."""
    change = {k:v for k,v in columns(title,profile).items()
              if k in ('LastMail','Status') and props.get(k,{}).get('type') == 'rich_text'}
    if change:
        kw.notion('data_sources/'+source,{'properties':change},'PATCH')
        print('UPGRADED columns',','.join(sorted(change)),flush=True)


def databases(parent, apply, profile='KW'):
    schema = schema_for(profile)
    parent = str(uuid.UUID(parent))
    stage('NOTION_PARENT_PAGE')
    page_info = kw.notion('pages/'+parent)
    if apply and (page_info.get('public_url') or page_info.get('archived') or page_info.get('in_trash')):
        raise PermissionError('Unsafe destination')
    stage('NOTION_CHILD_DATABASES')
    existing = {}
    path = 'blocks/'+parent+'/children'
    while True:
        page = kw.notion(path)
        for block in page['results']:
            if block['type'] != 'child_database':
                continue
            title = block['child_database']['title']
            if title not in schema:
                continue
            if title in existing:
                raise ValueError('duplicate KW database')
            existing[title] = block['id']
        if not page['has_more']:
            break
        path = 'blocks/'+parent+'/children?start_cursor='+kw.url.quote(page['next_cursor'],safe='')
    stage("NOTION_SCHEMA")
    ids = {}
    for title, db in existing.items():
        source, = kw.notion('databases/'+db)['data_sources']
        props = kw.notion('data_sources/'+source['id'])['properties']
        want = columns(title,profile)
        if any(k not in props or props[k]['type'] not in ((kw.kind(k),'rich_text') if k=='LastMail' else (kw.kind(k),))
               for k in schema[title]) or 'Key' in want and props['Key']['type'] != 'title':
            raise ValueError('schema')
        if apply:
            upgrade(source['id'],title,props,profile)
        ids[title] = source['id']
    print('Existing profile databases:',len(ids))
    if apply:
        for name in schema:
            if name in ids:
                continue
            props = columns(name,profile)
            created = kw.notion('databases', {'parent':{'type':'page_id','page_id':parent},
                'title':[{'text':{'content':name}}], 'initial_data_source':{'properties':props}})
            source, = created['data_sources']
            ids[name] = source['id']
    return ids

def read_mail(bodies=False):
    stage('FEISHU_SETTINGS')
    owner = kw.env('FEISHU_MAIL_ADDRESS')
    kw.env('FEISHU_MAIL_APP_PASSWORD')
    domain = owner.split('@')[1].lower()
    kw.core.INTERNAL_DOMAINS = frozenset([domain]+[x.strip().lower() for x in
        os.getenv('INTERNAL_DOMAINS','').split(',') if x.strip()])
    messages = list(collect(owner))
    stage('MAIL_ANALYSIS')
    rows = kw.plan(messages,owner)
    print('Projects:',len(rows[0]),'Ongoing:',len(rows[2]),'Review candidates:',len(rows[1]),'Automatic mail excluded:',
          sum(m['Direction']=='INBOUND' and kw.automatic(kw.normalize(m)) for m in messages))
    if bodies:
        add_previews(owner,messages,rows[1])
    return rows


def run(apply=False):
    stage('DESTINATION')
    profile, parent = destination(kw.env('MAIL_PROFILE'), os.getenv('NOTION_PARENT_PAGE_ID','').strip())
    if not apply:
        failed = []
        for name, probe in [('NOTION', lambda: databases(parent,False,profile)),
                            ('FEISHU', read_mail)]:
            try:
                probe()
            except Exception as exc:
                print('FAIL', name, reason(exc), flush=True)
                failed.append(name)
            else:
                print('PASS', name, flush=True)
        if failed:
            raise SystemExit('Check failed: ' + ', '.join(failed))
        return
    # Never start publishing if either precondition fails.
    databases(parent,False,profile)
    rows = read_mail(True)
    ids = databases(parent,True,profile)
    if len(set(ids.values())) != len(rows):
        raise ValueError('Separate sources required')
    stage('NOTION_SYNC')
    rows = rows[:2] + (kw.keep_edits(ids[profile+' 진행 중 프로젝트'],rows[2]),)
    for title, records, key in zip(schema_for(profile),rows,KEYS):
        kw.sync(ids[title],records,key)
    kw.retire(ids[profile+' 미회신 메일'],rows[1])
    stage('NOTION_READBACK')
    actual = databases(parent,False,profile)
    if actual != ids:
        raise ValueError('Destination changed')
    for label, title, records, key in zip(LABELS,schema_for(profile),rows,KEYS):
        kw.verify(ids[title], records, label, key)
    print('PASS NOTION_SYNC', flush=True)


if __name__ == '__main__':
    try:
        run(os.getenv('KW_MODE','check')=='apply')
    except Exception as error:
        raise SystemExit('KW stopped: '+reason(error)) from None
