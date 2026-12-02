"""Read-only repair suggestions tied to the most recent approved test execution."""
import re
import time
from app.workspace import approved_save as save
from app.workspace import file_explorer
from app.workspace.code_suggestion import suggest_code_change
from app.workspace.file_inspection import PreviewChanged

RESULT_TTL = 600
MAX_LOG_BYTES = 2400


def summarize(result):
    """Conservatively interpret the final standard unittest stderr summary.

    Counts are reported by the trusted script, not independently verified.
    Missing, inconsistent or truncated reports are unknown.
    """
    if any(result.get(k) for k in ('timed_out','output_limited','capture_incomplete')):
        return None
    tail = result.get('stderr', '').strip()
    m = re.search(r'(?:^|\n)Ran (\d{1,6}) tests? in \d+(?:\.\d+)?s\s*\n\s*(OK|FAILED)(?: \(([^\n()]*)\))?\Z', tail)
    if not m:
        return None
    total, status, details = int(m[1]), m[2], m[3]
    counts = dict(failures=0, errors=0, skipped=0, **{'expected failures':0,'unexpected successes':0})
    seen = set()
    for part in details.split(', ') if details else []:
        item = re.fullmatch(r'([a-z ]+)=(\d{1,6})', part)
        if not item or item[1] not in counts or item[1] in seen:
            return None
        seen.add(item[1]); counts[item[1]] = int(item[2])
    nonpass = sum(counts.values())
    failed = counts['failures'] + counts['errors'] + counts['unexpected successes']
    if nonpass > total or (status == 'OK') != (failed == 0) or result.get('exit_code') != (0 if status == 'OK' else 1):
        return None
    return {'total':total,'passed':total-nonpass,'failed':counts['failures'],'errors':counts['errors'],
            'skipped':counts['skipped'],'expected_failures':counts['expected failures'],'unexpected_successes':counts['unexpected successes']}


def check_result(result, execution_id, path, preview_hash, modified_at, draft):
    if (not result or result.get('id') != execution_id or result.get('test_run') is not True
            or result.get('path') != path or result.get('action') != 'python'
            or time.monotonic() - result.get('test_completed_at', -1e20) > RESULT_TTL
            or result.get('exit_code') in (None, 0)
            or any(result.get(k) for k in ('timed_out','output_limited','capture_incomplete'))):
        raise PreviewChanged('No current completed failed test execution for this file.')
    try:
        _, info, raw, text = save.snapshot(path)
    except save.SaveConflict:
        raise PreviewChanged('File changed during review.') from None
    if (raw != result.get('source') or save.signature(info) != result.get('test_signature')
            or save.sha(text.encode()) != preview_hash
            or file_explorer.metadata(file_explorer.ROOT / path, info)['modified_at'] != modified_at
            or draft != save.norm(text)):
        raise PreviewChanged('Test source or draft changed. Run the saved version again.')


def suggest_repair(result, execution_id, path, preview_hash, modified_at, draft, generate=None):
    check_result(result, execution_id, path, preview_hash, modified_at, draft)
    # Logs are untrusted data, and the user explicitly opts in to local model use.
    log = ('stderr:\n' + result.get('stderr','') + '\nstdout:\n' + result.get('stdout',''))
    log = log.encode('utf-8')[:MAX_LOG_BYTES].decode('utf-8', errors='ignore')
    kwargs = {'generate':generate} if generate is not None else {}
    answer = suggest_code_change(path, preview_hash, modified_at, draft,
        'Repair the implementation causing the reported failure. Preserve existing test cases, assertions and expected values. Do not hide or bypass failures.',
        failure_log=log, **kwargs)
    check_result(result, execution_id, path, preview_hash, modified_at, draft)
    return {**answer,'execution_id':execution_id}
