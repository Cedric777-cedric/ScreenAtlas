"""Open the current Demo, or start it when the port is free."""
import json, socket, sys, urllib.request, webbrowser

def main():
    url='http://127.0.0.1:8766'
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url+'/api/health',timeout=2) as r:data=json.load(r)
        if data.get('ok') and data.get('data',{}).get('product_version')=='discovery-v2-20261127':
            webbrowser.open(url);print('Current Screen Atlas Demo is already running: '+url);return
    except Exception:
        pass
    with socket.socket() as s:
        if s.connect_ex(('127.0.0.1',8766))==0:
            print('Port 8766 is occupied by an older or different service. Close its server window, then run this launcher again.');raise SystemExit(1)
    import server
    sys.argv=['server.py','--port','8766'];server.main()

if __name__=='__main__':main()
