"""Feishu Mail -> two KW databases under an existing Notion page."""
import datetime as dt
import hashlib
import imaplib
import os
import re
import ssl
from urllib.error import HTTPError
import uuid
from email.parser import BytesHeaderParser
from email.policy import default
from email.utils import parsedate_to_datetime
import kw

HEADERS = ('From','To','Cc','Subject','Date','Message-ID','In-Reply-To','References')
SCHEMA = {'KW Projects': ('LastMail','Subject'),
          'KW Reply Review': ('Subject','Evidence','Projects','Days')}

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
        pending = set(uids[start:start+40])
        status, parts = im.uid('FETCH', b','.join(sorted(pending)),
            '(UID BODY.PEEK[HEADER.FIELDS ('+' '.join(HEADERS)+')])')
        if status != 'OK':
            raise ValueError('fetch')
        for part in parts:
            if not isinstance(part, tuple):
                continue
            uid = re.search(rb'\bUID (\d+)\b', part[0]).group(1)
            pending.remove(uid)
            msg = BytesHeaderParser(policy=default).parsebytes(part[1])
            date = parsedate_to_datetime(str(msg['Date']))
            if date.tzinfo is None:
                date = date.replace(tzinfo=dt.timezone.utc)
            identity = b'|'.join([owner.lower().encode(),folder,validity,uid])
            yield {'Mail Key':hashlib.sha256(identity).hexdigest(), 'Direction':direction,
                   'Received At':date.isoformat(), 'From':str(msg.get('From','')),
                   'To':str(msg.get('To','')), 'CC':str(msg.get('Cc','')),
                   'Subject':str(msg.get('Subject','')), 'Message ID':str(msg.get('Message-ID','')),
                   'In Reply To':str(msg.get('In-Reply-To','')), 'References':str(msg.get('References',''))}
        if pending:
            raise ValueError('incomplete fetch')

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
        if props['Key']['type'] != 'title' or any(props[k]['type']!='rich_text' for k in schema[title]):
            raise ValueError('schema')
        ids[title] = source['id']
    print('Existing profile databases:',len(ids))
    if apply:
        for name, fields in schema.items():
            if name in ids:
                continue
            props = {k:{'rich_text':{}} for k in fields+('Owner','Status','Notes')}
            props['Key'] = {'title':{}}
            created = kw.notion('databases', {'parent':{'type':'page_id','page_id':parent},
                'title':[{'text':{'content':name}}], 'initial_data_source':{'properties':props}})
            source, = created['data_sources']
            ids[name] = source['id']
    return ids

def read_mail():
    stage('FEISHU_SETTINGS')
    owner = kw.env('FEISHU_MAIL_ADDRESS')
    kw.env('FEISHU_MAIL_APP_PASSWORD')
    domain = owner.split('@')[1].lower()
    kw.core.INTERNAL_DOMAINS = frozenset([domain]+[x.strip().lower() for x in
        os.getenv('INTERNAL_DOMAINS','').split(',') if x.strip()])
    messages = list(collect(owner))
    stage('MAIL_ANALYSIS')
    rows = kw.plan(messages,owner)
    print('Projects:',len(rows[0]),'Review candidates:',len(rows[1]))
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
    rows = read_mail()
    ids = databases(parent,True,profile)
    if len(set(ids.values())) != len(rows):
        raise ValueError('Separate sources required')
    stage('NOTION_SYNC')
    for title, records in zip(schema_for(profile),rows):
        kw.sync(ids[title],records)
    stage('NOTION_READBACK')
    actual = databases(parent,False,profile)
    if actual != ids:
        raise ValueError('Destination changed')
    for label, title, records in zip(('projects','review'),schema_for(profile),rows):
        kw.verify(ids[title], records, label)
    print('PASS NOTION_SYNC', flush=True)


if __name__ == '__main__':
    try:
        run(os.getenv('KW_MODE','check')=='apply')
    except Exception as error:
        raise SystemExit('KW stopped: '+reason(error)) from None
