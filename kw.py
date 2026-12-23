"""KW - read a dedicated Feishu mail table, optionally publish to Notion."""
import argparse
import datetime as dt
import json
import os
import time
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
    with http.urlopen(http.Request(endpoint, body, headers, method=method), timeout=30) as r:
        result = json.load(r)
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

def plan(rows, own):
    messages = [normalize(row) for row in rows if row.get('Mail Key') != '__QQ_FEISHU_SMOKE_V1__']
    if {m['direction'] for m in messages} != {'INBOUND','OUTBOUND'}:
        raise ValueError('Need inbound and outbound')
    projects = {}
    for m in sorted(messages,key=lambda m:core.when(m['received_at'])):
        ids = [s for group in (m['amea_numbers'],m['h_project_numbers']) for s in group.split(', ') if s]
        if len(ids)==1:
            projects[ids[0].upper()] = {'LastMail':m['received_at'], 'Subject':m['subject']}
    results, stats = core.analyze(messages,own_address=own)
    if stats['TRUNCATED']:
        raise ValueError('Candidate cap exceeded')
    queue = {}
    for values in results:
        r = dict(zip(core.HEAD,values))
        queue[r['Canonical Ingest Key']] = {'Subject':r['Subject / Thread'],'Evidence':r['Reply Evidence'],
            'Projects':r['Project IDs'],'Days':str(r['Waiting Days'])}
    return projects,queue

def notion(path,data=None,method=None):
    time.sleep(0.36)
    return request('https://api.notion.com/v1/'+path,data,env('NOTION_TOKEN'),method)

def snapshot(source):
    index = {}
    query = {}
    while True:
        page = notion('data_sources/'+source+'/query',query)
        for row in page['results']:
            key = ''.join(t['plain_text'] for t in row['properties']['Key']['title'])
            if not key or key in index:
                raise ValueError('Notion key invalid')
            index[key] = row
        if not page['has_more']:
            break
        query['start_cursor'] = page['next_cursor']
    return index


def matches(row, fields):
    return all(''.join(t['plain_text'] for t in row['properties'][k]['rich_text']) == v[:1900]
               for k,v in fields.items())


def verify(source, rows, label):
    index = snapshot(source)
    missing = len(rows.keys() - index.keys())
    different = sum(not matches(index[k],rows[k]) for k in rows.keys() & index.keys())
    print('READBACK',label,'planned',len(rows),'stored',len(index),'missing',missing,
          'different',different,'duplicates',0,'extra',len(index.keys()-rows.keys()),flush=True)
    if missing or different:
        raise ValueError('Readback mismatch')


def sync(source, rows):
    index = snapshot(source)
    created = updated = skipped = 0
    for key, fields in rows.items():
        if len(key)>1900:
            raise ValueError('Key too long')
        props = {k:{'rich_text':[{'text':{'content':v[:1900]}}]} for k,v in fields.items()}
        if key in index:
            current = index[key]
            if fields.keys() <= current['properties'].keys() and matches(current, fields):
                skipped += 1
                continue
            notion('pages/'+current['id'],{'properties':props},'PATCH')
            updated += 1
        else:
            props['Key'] = {'title':[{'text':{'content':key}}]}
            notion('pages',{'parent':{'type':'data_source_id','data_source_id':source},'properties':props})
            created += 1
    print('SYNC created', created, 'updated',updated,'unchanged',skipped,flush=True)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--apply',action='store_true')
    args = parser.parse_args()
    core.INTERNAL_DOMAINS = frozenset(x.strip().lower() for x in env('INTERNAL_DOMAINS').split(','))
    projects,queue = plan(feishu(),env('OWN_ADDRESS'))
    print('Projects:',len(projects),'Review candidates:',len(queue))
    if args.apply:
        a,b = env('PROJECT_SOURCE_ID'),env('REVIEW_SOURCE_ID')
        if a==b:
            raise ValueError('Separate sources required')
        sync(a,projects)
        sync(b,queue)

if __name__=='__main__':
    main()
