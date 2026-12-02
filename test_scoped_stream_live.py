"""Real local API tests. Pass the API token through stdin, never argv."""
import http.client
import json
import sys
import uuid

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
if PORT not in (8000, 5173):
    raise SystemExit('Use port 8000 or 5173.')
TOKEN = sys.stdin.readline().strip()
if len(TOKEN) != 64:
    raise SystemExit('Valid local API token required.')


def call(method, path, data=None, *, token=TOKEN, operation=None):
    connection = http.client.HTTPConnection('127.0.0.1', PORT, timeout=240)
    headers = {'Accept': 'application/json'}
    if token is not None: headers['Authorization'] = 'Bearer ' + token
    if operation is not None: headers['X-Agent-Operation-ID'] = operation
    body = None
    if data is not None:
        body = json.dumps(data).encode('utf-8')
        headers['Content-Type'] = 'application/json'
    try:
        connection.request(method,path,body,headers)
        response = connection.getresponse()
        return response.status, json.loads(response.read())
    finally: connection.close()


def check(name, condition):
    if not condition: raise AssertionError(name)
    print('PASS:', name, flush=True)


def get(path):
    status,data=call('GET',path)
    if status != 200: raise RuntimeError(f'GET failed: HTTP {status}')
    return data


def new_chat(title):
    status,data=call('POST','/api/conversations',{'title':title})
    check('Create conversation',status==201)
    return data['id']


def turns(chat): return get('/api/conversations/'+chat)['turns']


def stream(chat, message, *, scoped=True, cancel=False):
    op=str(uuid.uuid4())
    endpoint=f'/api/conversations/{chat}/'+('agent/stream' if scoped else 'stream')
    connection=http.client.HTTPConnection('127.0.0.1',PORT,timeout=240)
    events=[]; cancel_status=None; terminal=None
    try:
        connection.request('POST',endpoint,json.dumps({'message':message}).encode(),{
            'Authorization':'Bearer '+TOKEN, 'Content-Type':'application/json',
            'Accept':'application/x-ndjson','X-Agent-Operation-ID':op})
        response=connection.getresponse()
        check('Authenticated stream HTTP 200',response.status==200)
        while True:
            line=response.readline()
            if not line: break
            if not line.strip(): continue
            event=json.loads(line)
            events.append(event)
            if event['type']=='start':
                check('Correct mode and conversation ID',event['mode']==('scoped' if scoped else 'conversation') and event['conversation_id']==chat)
            elif event['type']=='delta':
                # Print only harmless test output, never API tokens.
                print(event['text'],end='',flush=True)
            elif event['type']=='progress': print('\n'+event['message'],flush=True)
            if cancel and event['type']=='delta' and cancel_status is None:
                cancel_status,_=call('POST',f'/api/operations/{op}/cancel')
                print('\nStop HTTP',cancel_status,flush=True)
            if event['type'] in ('result','cancelled','error'):
                if terminal is not None: raise AssertionError('Multiple terminal events')
                terminal=event
        print()
    finally: connection.close()
    check('Terminal event received',terminal is not None)
    if cancel:
        if terminal['type']=='result':
            raise AssertionError('Generation completed before Stop took effect. Cancellation test inconclusive; rerun this test on an idle agent.')
        check('Stop accepted and confirmed',cancel_status==202 and terminal['type']=='cancelled')
    else:
        check('Completed result',terminal['type']=='result')
    check('Worker available',call('GET','/api/status')[0]==200)
    check('Finished operation no longer cancellable',call('POST',f'/api/operations/{op}/cancel')[0]==404)
    return terminal, events


def main():
    history_before=get('/api/history?limit=20')
    previous=get('/api/analytics/performance?limit=1')['records']
    cutoff=max((r['id'] for r in previous),default=0)
    a=new_chat('Scoped streaming test A'); b=new_chat('Scoped streaming test B')
    path=f'/api/conversations/{a}/agent/stream'
    op=str(uuid.uuid4())
    for token in (None,'invalid-test-token'):
        check('Unauthorized stream rejected',call('POST',path,{'message':'Hello'},token=token,operation=op)[0]==401)
    check('Operation ID required',call('POST',path,{'message':'Hello'})[0]==422)
    check('Malformed operation ID rejected',call('POST',path,{'message':'Hello'},operation='invalid')[0]==422)
    check('Restricted command rejected',call('POST',path,{'message':'/run demo.py'},operation=op)[0]==422)
    check('Invalid cancellation token rejected',call('POST',f'/api/operations/{op}/cancel',token='invalid-test-token')[0]==401)
    # Use distinct harmless labels that do not trigger identifier-based auto-RAG.
    stream(a,'My project is called Violet Lantern. Reply briefly to acknowledge.')
    stream(b,'My project is called Silver Compass. Reply briefly to acknowledge.')
    ra,ea=stream(a,'What is my project called? Answer with the project name only.')
    rb,eb=stream(b,'What is my project called? Answer with the project name only.')
    check('A recalls its own project','violet lantern' in ra['reply'].lower() and 'silver compass' not in ra['reply'].lower())
    check('B recalls its own project','silver compass' in rb['reply'].lower() and 'violet lantern' not in rb['reply'].lower())
    check('Independent histories contain two completed turns',len(turns(a))==len(turns(b))==2)
    result,events=stream(a,'/calc 25*48')
    check('Read-only calculator',result['route']=='tool' and '1200' in result['reply'])
    check('Tool result has no invented token metrics',result['metrics']=={} and not any(e['type']=='delta' for e in events))
    result,events=stream(a,'/rag What voltage does Cedar-731 use?')
    check('Explicit RAG route and sources',result['route']=='rag' and 'Retrieved sources:' in result['reply'])
    result,events=stream(b,'Explain what a neural network is in 100 words.',scoped=False)
    check('Original persistent stream preserved',len([e for e in events if e['type']=='delta'])>=2)
    before=len(turns(b))
    stream(b,'Write a detailed 800-word explanation of artificial intelligence, including history, examples, applications, limitations and future research.',cancel=True)
    check('Cancelled response not saved',len(turns(b))==before)
    check('Legacy history unchanged',get('/api/history?limit=20')==history_before)
    rows=[r for r in get('/api/analytics/performance?limit=100')['records'] if r['id']>cutoff]
    check('Scoped model metrics recorded',any(r['operation']=='scoped' and r['outcome']=='completed' and r['generated_tokens'] is not None for r in rows))
    check('Persistent stream metrics recorded',any(r['operation']=='conversation' and r['outcome']=='completed' for r in rows))
    check('Cancellation recorded without token metrics',any(r['operation']=='scoped' and r['outcome']=='cancelled' and r['generated_tokens'] is None for r in rows))
    check('Calculator recorded without token metrics',any(r['operation']=='/calc' and r['outcome']=='completed' and r['generated_tokens'] is None for r in rows))
    check('No conversation IDs or test prompt stored in metrics',all(a not in str(r) and b not in str(r) and 'Violet Lantern' not in str(r) for r in rows))
    print('\nALL SCOPED STREAM LIVE TESTS PASSED')
    print('Test chats remain saved for inspection. Archive them if desired.')

if __name__=='__main__': main()
