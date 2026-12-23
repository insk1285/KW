"""Offline core adapted from MasterOS qq_mail_ingest, unanswered_auto, unanswered_reply_review.
Python 3.10+. Run directly for synthetic checks. No network or credentials.
Configure INTERNAL_DOMAINS, DELEGATES and SYSTEM_SENDERS before using real headers.
analyze returns (rows in HEAD order, counts); provide normalized dictionaries as below.
"""
import datetime as dt
import re
from collections import Counter, defaultdict
from email.utils import getaddresses
KST = dt.timezone(dt.timedelta(hours=9))
INTERNAL_DOMAINS = frozenset()
DELEGATES = SYSTEM_SENDERS = frozenset()
def project_ids(subject):
    return {
        "AMEA": ", ".join(sorted(set(re.findall(r"AMEA\d{7,}", subject, re.I)))),
        "H Project": ", ".join(sorted(set(re.findall(r"\bH[- ]?(?:\d{5,}|\d{2,}[A-Z]{1,4}\d{3,})\b", subject, re.I)))),
    }

def norm_subject(value):
    value=str(value or "").strip()
    prev=None
    while value!=prev:
        prev=value
        value=re.sub(r"^(?:re|fw|fwd|답장|전달)\s*[:：]\s*","",value,flags=re.I).strip()
    return re.sub(r"\s+"," ",value).casefold()

def addresses(value):
    return {addr.casefold() for _,addr in getaddresses([str(value or "")]) if addr}

def when(value):
    try:
        parsed=dt.datetime.fromisoformat(str(value))
        return (parsed if parsed.tzinfo else parsed.replace(tzinfo=KST)).astimezone(dt.timezone.utc)
    except (ValueError,TypeError):return None

def truth(value):
    return str(value or "").strip().upper() in ("TRUE", "YES", "1")



HEAD = [
    "Priority", "Waiting Days", "Last Customer Mail (KST)", "Customer Email",
    "Subject / Thread", "Project IDs", "Reply Evidence", "Suggested Action",
    "Assessment", "Thread Identity", "Mail UID", "Last Possible Outbound (KST)",
    "To", "Cc", "Canonical Ingest Key", "Source Fetched (UTC)",
    "Checked (UTC)", "Source Coverage", "Manual Decision Source",
]
AUDIT_HEAD = ["Metric", "Value", "Explanation"]
CAP = 1500
UTC = dt.timezone.utc

ID_PATTERN = re.compile(r"<[^<>\s]+>")

def ids(value):
    """Parse Message-ID / In-Reply-To / References without substring matches."""
    s = str(value or "").strip().casefold()
    items = set(ID_PATTERN.findall(s))
    if not items and s and "@" in s and not any(c.isspace() for c in s):
        items = {"<" + s.strip("<>") + ">"}
    return items


def ordered_refs(value):
    return ID_PATTERN.findall(str(value or "").strip().casefold())


def internal(addr):
    return addr.rpartition("@")[2].casefold() in INTERNAL_DOMAINS


def exclusions_from_tables(mail_exclusions, sender_exclusions, sender_rules):
    banned_ids = set()
    thread_blocks = []
    sender_patterns = []
    for row in mail_exclusions:
        if truth(row.get("restore")):
            continue
        uid = str(row.get("uid", "")).strip().casefold()
        if uid:
            banned_ids.add(uid)
        cutoff = when(row.get("excluded_through_at")) or when(row.get("excluded_at"))
        sender = addresses(row.get("from_email"))
        subject = norm_subject(row.get("thread_subject") or row.get("subject"))
        if cutoff and sender and subject:
            thread_blocks.append((sender, subject, cutoff))
    for row in sender_exclusions:
        if truth(row.get("restore")):
            continue
        pat = str(row.get("sender_pattern", "")).strip().casefold()
        kind = str(row.get("match_type", "")).strip().casefold()
        if pat and kind in ("exact", "domain", "contains"):
            sender_patterns.append((pat, kind))
    for row in sender_rules:
        if not truth(row.get("active")):
            continue
        if str(row.get("default_action", "")).strip().upper() not in (
            "IGNORE", "ARCHIVE", "SALESFORCE_PIPELINE"
        ):
            continue
        pat = str(row.get("sender_pattern", "")).strip().casefold()
        kind = str(row.get("match_type", "")).strip().casefold()
        if pat and kind in ("exact", "prefix", "contains"):
            sender_patterns.append((pat, kind))
    return banned_ids, thread_blocks, sender_patterns


def is_ignored(address_set, patterns):
    for email in address_set:
        for pat, kind in patterns:
            if kind == "exact" and email == pat:
                return True
            if kind == "domain" and email.endswith("@" + pat.lstrip("@")):
                return True
            if kind == "contains" and pat in email:
                return True
            if kind == "prefix" and email.split("@")[0].startswith(pat):
                return True
    return False


def parse(messages):
    parsed = []
    seen = set()
    for row in messages:
        if row.get("direction") not in ("INBOUND", "OUTBOUND"):
            continue
        key = str(row.get("ingest_key", "")).strip()
        if not key or key in seen:
            continue
        seen.add(key)
        at = when(row.get("received_at"))
        if at is None:
            continue
        item = dict(row)
        item["_at"] = at
        item["_sender"] = addresses(row.get("from_email"))
        item["_to"] = addresses(row.get("recipient_to")) | addresses(row.get("cc"))
        item["_subject"] = norm_subject(row.get("subject"))
        item["_id"] = next(iter(ids(row.get("message_id"))), "")
        item["_references"] = ids(row.get("references")) | ids(row.get("in_reply_to"))
        refs_ordered = ordered_refs(row.get("references")) or ordered_refs(row.get("in_reply_to"))
        item["_root"] = refs_ordered[0] if refs_ordered else item["_id"] or key.casefold()
        parsed.append(item)
    return parsed


def analyze(messages, mail_exclusions=(), sender_exclusions=(), sender_rules=(),
            *, own_address, now=None, lookback_days=60, min_days=2, max_days=30):
    """Return candidate rows and sanitized evidence counts. Never claim no reply."""
    now = now or dt.datetime.now(UTC)
    if now.tzinfo is None:
        raise ValueError("Timezone-aware now required")
    now = now.astimezone(UTC)
    owners = addresses(own_address)
    if not owners:
        raise ValueError("OWN_ADDRESS_REQUIRED")
    lookback = max(1, min(60, int(lookback_days)))
    min_days = max(1, min(60, int(min_days)))
    max_days = max(min_days, min(60, int(max_days)))
    banned_ids, blocked_threads, patterns = exclusions_from_tables(
        mail_exclusions, sender_exclusions, sender_rules
    )
    parsed = parse(messages)
    inbound = []
    outbound = []
    for row in parsed:
        if row["direction"] == "OUTBOUND":
            outbound.append(row)
        elif row["_sender"] & DELEGATES and any(
            not internal(addr) for addr in row["_to"]
        ):
            outbound.append(row)  # An internal teammate copied our mailbox.
        else:
            inbound.append(row)
    sent_by_id = defaultdict(list)
    sent_by_subject = defaultdict(list)
    for sent in outbound:
        external = {a for a in sent["_to"] if not internal(a)}
        for recipient in external:
            if sent["_subject"]:
                sent_by_subject[(recipient, sent["_subject"])].append(sent)
            for referenced_id in sent["_references"]:
                sent_by_id[(recipient, referenced_id)].append(sent)

    conversations = {}
    scanned = 0
    excluded = 0
    for row in inbound:
        sender_set = row["_sender"]
        if not sender_set or not row["_subject"]:
            continue
        if sender_set & SYSTEM_SENDERS or all(internal(x) for x in sender_set):
            continue
        if not row["_to"] & owners:
            continue
        if not dt.timedelta(0) <= now - row["_at"] <= dt.timedelta(days=lookback):
            continue
        scanned += 1
        # The original UID exclusion contract includes inbox:<imap_uid>.
        uid = str(row.get("imap_uid", "")).strip()
        key = str(row.get("ingest_key", "")).casefold()
        if key in banned_ids or uid.casefold() in banned_ids or (
            "inbox:" + uid.casefold() in banned_ids
        ):
            excluded += 1
            continue
        if is_ignored(sender_set, patterns):
            excluded += 1
            continue
        if any(
            sender_set & blocked_sender and row["_subject"] == subject
            and row["_at"] <= cutoff
            for blocked_sender, subject, cutoff in blocked_threads
        ):
            excluded += 1
            continue
        # Root Message-ID identifies independent, same-subject conversations.
        # Fallback to the ingest key rather than merging unrelated threads.
        identity = (tuple(sorted(sender_set)), row["_subject"], row["_root"])
        current = conversations.get(identity)
        if current is None or row["_at"] > current["_at"]:
            conversations[identity] = row

    results = []
    counts = Counter()
    last_fetch = max(
        (when(row.get("fetched_at_utc")) for row in parsed
         if when(row.get("fetched_at_utc")) is not None),
        default=None,
    )
    for row in conversations.values():
        sender_set = row["_sender"]
        sent_later = []
        for addr in sender_set:
            sent_later.extend(
                s for s in sent_by_subject.get((addr, row["_subject"]), [])
                if s["_at"] >= row["_at"]
            )
        dedup = {s["ingest_key"]: s for s in sent_later}
        sent_later = list(dedup.values())
        # Message-ID must explicitly reference the *latest* incoming email.
        # References to an older mail cannot close a renewed customer question.
        exact = []
        if row["_id"]:
            for addr in sender_set:
                exact.extend(
                    s for s in sent_by_id.get((addr, row["_id"]), [])
                    if s["_at"] >= row["_at"]
                )
        if exact:
            counts["EXACT_REPLY_EVIDENCE"] += 1
            continue
        days = max(0, (now.astimezone(KST).date()
                       - row["_at"].astimezone(KST).date()).days)
        if sent_later:
            evidence = "POSSIBLE_SUBJECT_MATCH"
            action = "보낸메일 대화 연결 확인"
            counts[evidence] += 1
        else:
            evidence = "NO_REPLY_EVIDENCE"
            action = "회신 필요 여부 검토"
            counts[evidence] += 1
        priority = ("WATCH" if days < min_days else
                    "P0" if days >= 6 and days <= max_days else
                    "P1" if days >= 3 and days <= max_days else
                    "P2" if days <= max_days else "OLD_REVIEW")
        if priority == "WATCH":
            action = "관찰 중 · 경과일 미달"
        if priority == "OLD_REVIEW":
            action = "장기 미회신 · 조치 필요성 재검토"
        ids_text = " | ".join(filter(None, [
            str(row.get(field, "")) for field in
            ("amea_numbers", "h_project_numbers", "sam_numbers", "batch_numbers")
        ]))
        newest_sent = max((r["_at"] for r in sent_later), default=None)
        results.append([
            priority, days, row["_at"].astimezone(KST).strftime("%Y-%m-%d %H:%M"),
            ", ".join(sorted(sender_set)), str(row.get("subject", ""))[:500],
            ids_text, evidence, action, "CANDIDATE_NOT_CONFIRMED",
            row["_root"], "inbox:" + str(row.get("imap_uid", "")),
            newest_sent.astimezone(KST).strftime("%Y-%m-%d %H:%M") if newest_sent else "",
            row.get("recipient_to", ""), row.get("cc", ""),
            row.get("ingest_key", ""), row.get("fetched_at_utc", ""),
            now.isoformat(), "STAGING_METADATA_PARTIAL_HISTORY",
            "BI Mail Review & Exclusions (manual)",
        ])
    weight = {"P0":0,"P1":1,"P2":2,"WATCH":3,"OLD_REVIEW":4}
    results.sort(key=lambda r: (weight[r[0]], -int(r[1]), r[2], r[10]))
    counts["SCAN_CUSTOMER_MESSAGES"] = scanned
    counts["EXCLUDED_MESSAGES"] = excluded
    counts["INBOUND_METADATA"] = len(inbound)
    counts["OUTBOUND_METADATA"] = len(outbound)
    counts["THREADS_REVIEWED"] = len(conversations)
    counts["ROWS_WRITTEN"] = min(len(results), CAP)
    counts["TRUNCATED"] = max(0, len(results) - CAP)
    counts["SOURCE_LAST_FETCH_UTC"] = last_fetch.isoformat() if last_fetch else ""
    counts["SOURCE_LAST_FETCH_AGE_HOURS"] = (
        round((now-last_fetch).total_seconds()/3600, 1) if last_fetch else ""
    )
    return results[:CAP], counts



if __name__ == '__main__':
    own, client = 'owner@example.org', 'customer@example.net'
    t = dt.datetime(2026, 1, 10, tzinfo=UTC)
    m = dict(direction='INBOUND', ingest_key='box:inbox:1:42', imap_uid='42',
             received_at=(t-dt.timedelta(days=4)).isoformat(), from_email=client,
             recipient_to=own, cc='', subject='AMEA1234567 H-12345',
             message_id='<42@example.net>', references='', in_reply_to='')
    p = project_ids(m['subject'])
    assert p == {'AMEA':'AMEA1234567','H Project':'H-12345'}
    m.update(amea_numbers=p['AMEA'],h_project_numbers=p['H Project'])
    s = dict(m, direction='OUTBOUND', ingest_key='box:sent:1:11', imap_uid='11',
             message_id='<11@example.org>', from_email=own, recipient_to=client,
             received_at=(t-dt.timedelta(days=3)).isoformat())
    def check(*messages):
        return [dict(zip(HEAD,r)) for r in analyze(messages, own_address=own, now=t)[0]]
    assert check(m)[0]['Reply Evidence']=='NO_REPLY_EVIDENCE'
    assert check(m,s)[0]['Reply Evidence']=='POSSIBLE_SUBJECT_MATCH'
    s['in_reply_to']=m['message_id']
    assert check(m,s)==[]
    assert check(m,s,dict(m, ingest_key='box:inbox:1:43',imap_uid='43',
        received_at=(t-dt.timedelta(days=2)).isoformat(), message_id='<43@example.net>',
        references=m['message_id']))[0]['Mail UID']=='inbox:43'
    print('PASS 5 synthetic checks')

