"""Forward one non-wireless Pico via USB. Run one copy for each serial port."""
import argparse
import getpass
import json
import os
import re
import time
import urllib.error
import urllib.request

def forward(line, endpoint, key):
    sample = json.loads(line)
    if not isinstance(sample, dict) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,31}', str(sample.get('id',''))):
        raise ValueError('Unexpected node name')
    # Do not allow a serial device to choose the URL, key or request type.
    payload = {k:sample[k] for k in ('id','board','serial','sensor','ok')}
    payload['signal'] = 0
    if payload['ok']:
        payload.update(t=sample['t'], h=sample['h'])
    req = urllib.request.Request(endpoint,json.dumps(payload,allow_nan=False).encode(),
        {'Content-Type':'application/json','X-Key':key})
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*args):
            return None
    with urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect).open(req,timeout=5) as reply:
        print(payload['id'],reply.status,'reading' if payload['ok'] else 'check wiring',flush=True)

def main():
    import serial
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('port',help='COM5 or /dev/ttyACM0')
    parser.add_argument('server',help='Example http://192.168.1.50:8787')
    args=parser.parse_args()
    if not re.fullmatch(r'https?://[A-Za-z0-9.-]+(:[0-9]+)?/?',args.server):
        parser.error('Provide only the server base URL, including http:// or https://')
    key=os.environ.get('SENSOR_KEY') or getpass.getpass('Desert Tabby sensor key: ')
    while True:
        try:
            with serial.Serial(args.port,115200,timeout=2) as port:
                while True:
                    line=port.read_until(size=512)
                    if not line.strip():
                        continue
                    try:
                        forward(line,args.server.rstrip('/')+'/sample',key)
                    except (KeyError,ValueError,TypeError):
                        print('Ignored incomplete serial frame',flush=True)
                    except (urllib.error.URLError,TimeoutError,OSError) as exc:
                        print('Upload failed:',exc,flush=True)
        except serial.SerialException as exc:
            print('Waiting for USB:',exc,flush=True)
            time.sleep(3)

if __name__=='__main__':
    main()
