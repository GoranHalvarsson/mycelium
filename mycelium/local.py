"""One loopback-only process per generation. No tools, prior chat or feedback."""
import contextlib
import json
import os
from pathlib import Path
import socket
import subprocess
import time
import urllib.request

NAMES={"smollm2":"SmolLM2-1.7B-Instruct-Q4_K_M","qwen25":"Qwen2.5-3B-Instruct-Q4_K_M",
       "llama32":"Llama-3.2-1B-Instruct-Q4_K_M"}
class LocalOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None

def cache():
    return Path(os.environ.get("MYCEL_CACHE",Path.home()/".cache/mycel-06")).resolve()

@contextlib.contextmanager
def serve(model):
    if model not in NAMES: raise ValueError("Unsupported model")
    root=cache()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        port=sock.getsockname()[1]
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),LocalOnly())
    def post(path,data=None):
        req=urllib.request.Request(f"http://127.0.0.1:{port}"+path,
            headers={"Content-Type":"application/json"},data=json.dumps(data).encode() if data else None)
        with opener.open(req,timeout=140 if data else 2) as r:
            return json.loads(r.read(300000))
    args=[str(root/"runtime/llama-server"),"-m",str(root/(model+".gguf")),
          "--alias",NAMES[model],"-t","4","-c","4096","-np","1","--host","127.0.0.1",
          "--port",str(port),"--no-webui","--no-warmup","--offline","--cache-ram","0","--no-slots"]
    start=time.monotonic()
    proc=subprocess.Popen(args,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                          env={"HOME":str(root),"PATH":os.environ["PATH"]},cwd=root)
    try:
        while time.monotonic()-start<90:
            if proc.poll() is not None:
                raise RuntimeError(f"server exited with {proc.returncode}")
            try:
                if post("/health").get("status")=="ok": break
            except OSError:
                pass
            time.sleep(.15)
        else:
            raise TimeoutError("Loading model")
        def infer(request):
            t=time.monotonic()
            reply=post("/v1/chat/completions",request)
            first=reply['choices'][0]
            return dict(model=reply['model'],content=first["message"]["content"],usage=reply["usage"],
                        stop=first["finish_reason"],server=proc.pid,seconds=round(time.monotonic()-t,3))
        yield infer
    finally:
        proc.terminate()
        try: proc.wait(5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def verify(model):
    """Check local assets against pinned hashes. No downloader is invoked."""
    import hashlib
    if model not in NAMES:
        raise ValueError("Choose a supported local model")
    directory=cache()
    script=Path(__file__).resolve().parents[1]/"assets.sh"
    expected={parts[1]:parts[2] for line in script.read_text().splitlines()
              if (parts:=line.split()) and parts[0]=="fetch_asset" and len(parts)==4}
    path=directory/(model+".gguf")
    binary=directory/"runtime"/"llama-server"
    if not path.is_file() or not binary.is_file():
        raise FileNotFoundError(f"Local model or runtime missing in {directory}. See README.md")
    h=hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda:f.read(2**20),b""):
            h.update(chunk)
    if h.hexdigest()!=expected[path.name]:
        raise ValueError("Model file differs from pinned download")
    return h.hexdigest()
