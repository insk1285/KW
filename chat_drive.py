"""One-shot KW Feishu text snapshots. No mail, Notion or send API."""
import datetime as dt
import gzip
import hashlib
import json
import re
import time
import uuid
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler

FOLDER = '1mBOWp0o4sahIiSt0NzQiDebLySsTxJ8Y'
ROOT = '14_eq2KMIWYGqbZZImGcOC5N59O6aZ80Y'
IM = 'https://open.feishu.cn/open-apis/im/v1/'
DRIVE = 'https://www.googleapis.com/drive/v3/files'
UPLOAD = 'https://www.googleapis.com/upload/drive/v3/files'
LIMIT = 8 * 1024 * 1024


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def call(endpoint, token, params, body=None, content_type=None):
    headers = {'Authorization': 'Bearer '+token}
    if body is not None:
        headers['Content-Type'] = content_type
    req = Request(endpoint+'?'+urlencode(params), data=body, headers=headers)
    with build_opener(NoRedirect).open(req, timeout=45) as res:
        return json.load(res)


def pages(token, path, **query):
    seen = set()
    while True:
        try:
            result = call(IM+path,token,query)
        except HTTPError as exc:
            if exc.code != 400:
                raise
            result = json.load(exc)
            if not result.get('code'):
                raise
        if result.get('code') != 0:
            code = result.get('code')
            if type(code) is int:
                print('Feishu API code',code)
            if path=='messages' and code in (230002,230013):
                raise ChatUnavailable()
            raise RuntimeError('Feishu request rejected')
        data = result['data']
        yield from data.get('items') or []
        if not data['has_more']:
            break
        cursor = data['page_token']
        if not cursor or cursor in seen:
            raise ValueError('pagination')
        seen.add(cursor)
        query['page_token'] = cursor


def verify_private(token):
    for folder in [ROOT,FOLDER]:
        meta = call(DRIVE+'/'+folder,token,{'fields':'id,ownedByMe,shared,trashed,mimeType,parents,capabilities(canAddChildren)'})
        if (meta['id'] != folder or meta['shared'] is not False or not meta['ownedByMe']
            or meta['trashed'] or meta['mimeType'] != 'application/vnd.google-apps.folder'
            or not meta['capabilities']['canAddChildren'] or
            (folder==FOLDER and meta['parents'] != [ROOT])):
            raise PermissionError('private folder required')


def collect(token, extra, end):
    start = end - 7*86400
    groups = {g['chat_id'] for g in pages(token,'chats',page_size=100)}
    all_ids = groups | set(extra)
    if any(not re.fullmatch(r'oc_[A-Za-z0-9_-]+',key) for key in all_ids):
        raise ValueError('invalid chat id')
    out = {}
    denied = skipped = 0
    for key in sorted(all_ids):
        try:
            for m in pages(token,'messages',container_id_type='chat',container_id=key,
                           start_time=str(start),end_time=str(end),page_size=50,
                           sort_type='ByCreateTimeAsc'):
                if m['chat_id'] != key:
                    raise ValueError('wrong chat')
                ts = int(m['create_time'])
                if not start*1000 <= ts < end*1000 or m.get('deleted') or m['msg_type']!='text':
                    skipped += 1
                    continue
                text = json.loads(m['body']['content']).get('text')
                if not isinstance(text,str):
                    raise ValueError('text missing')
                mid = m['message_id']
                out[(key,mid)] = dict(chat_id=key,message_id=mid,created_ms=ts,
                    updated_ms=m.get('update_time'),sender_id=(m.get('sender') or {}).get('id'),
                    parent_id=m.get('parent_id'),thread_id=m.get('thread_id'),text=text)
        except ChatUnavailable:
            denied += 1
    print('Group IDs:',len(groups),'Additional IDs:',len(all_ids-groups),
          'Inaccessible chats:',denied,'Skipped items:',skipped,'Unique texts:',len(out))
    print('Direct chats require supplied IDs. Coverage is partial.')
    return sorted(out.values(),key=lambda x:(x['created_ms'],x['message_id'])),denied


class ChatUnavailable(Exception):
    pass


def encode(rows):
    raw = ''.join(json.dumps(row,ensure_ascii=False,sort_keys=True)+'\n' for row in rows)
    return gzip.compress(raw.encode('utf-8'),mtime=0)


def upload(token, rows):
    payload = encode(rows)
    if len(payload)>LIMIT:
        if len(rows)==1:
            raise ValueError('size')
        n=len(rows)//2
        return upload(token,rows[:n])+upload(token,rows[n:])
    digest = hashlib.sha256(payload).hexdigest()
    stamp = dt.datetime.fromtimestamp(rows[0]['created_ms']/1000,dt.timezone.utc).date()
    name = f'kw-text-{stamp}-{digest[:24]}.jsonl.gz'
    fields='id,sha256Checksum,parents,shared'
    previous = call(DRIVE, token, {'q':f"'{FOLDER}' in parents and trashed=false and name='{name}'",
                                  'fields':f'files({fields}),nextPageToken'})
    matches = previous['files']
    if matches:
        result, = matches
    else:
        meta=json.dumps({'name':name,'parents':[FOLDER],'mimeType':'application/gzip'}).encode()
        b=uuid.uuid4().hex
        body=(f'--{b}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n'.encode()
              +meta+f'\r\n--{b}\r\nContent-Type: application/gzip\r\n\r\n'.encode()
              +payload+f'\r\n--{b}--\r\n'.encode())
        result=call(UPLOAD,token,{'uploadType':'multipart','fields':fields},
                    body,'multipart/related; boundary='+b)
    if result['sha256Checksum']!=digest or result['shared'] is not False or result['parents']!=[FOLDER]:
        raise ValueError('Drive verification')
    return int(not matches)


def run(feishu, drive, extra=(), save=False):
    if not feishu.strip() or not drive.strip():
        raise ValueError('credentials')
    print('Checking private Google Drive destination')
    verify_private(drive)
    print('Reading Feishu user-visible chats (7 days)')
    rows,denied = collect(feishu,extra,int(time.time()))
    if save and rows:
        verify_private(drive)
        print('Verified new files:',upload(drive,rows))
    else:
        print('No files written')
    if denied:
        raise ChatUnavailable('incomplete')


if __name__=='__main__':
    import os
    try:
        run(os.environ['FEISHU_USER_ACCESS_TOKEN'],os.environ['GOOGLE_DRIVE_ACCESS_TOKEN'],
            os.getenv('EXTRA_CHAT_IDS','').replace(',',' ').split(),os.getenv('CHAT_MODE')=='save')
    except Exception as exc:
        raise SystemExit('Stopped: '+type(exc).__name__) from None
