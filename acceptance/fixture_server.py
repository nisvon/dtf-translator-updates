"""Loopback-only test double for the setup check, exclusively for an empty QA VM."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import datetime
import json
import ssl
import threading
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID


def launch(directory):
    name = "api.openai.com"
    key = rsa.generate_private_key(public_exponent=65537,key_size=2048)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,"DTF local setup fixture")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now-datetime.timedelta(minutes=1))
            .not_valid_after(now+datetime.timedelta(minutes=10))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]),critical=False)
            .add_extension(x509.BasicConstraints(ca=True,path_length=0),critical=True)
            .sign(key,hashes.SHA256()))
    pem = directory / "fixture.pem"
    private = directory / "fixture-private.pem"
    pem.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    private.write_bytes(key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(str(pem),str(private))
    private.unlink()
    class Count(BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass
        def do_POST(self):
            if (self.path != "/v1/responses/input_tokens"
                    or self.headers.get("Authorization") != "Bearer sk-local-offline-example"):
                self.send_error(403)
                return
            raw=self.rfile.read(int(self.headers['Content-Length']))
            assert json.loads(raw)["input"] == "Test"
            print("Synthetic count request handled locally",flush=True)
            data=b'{"object":"response.input_tokens","input_tokens":3}'
            self.send_response(200)
            self.send_header("Content-Type","application/json")
            self.send_header("Content-Length",str(len(data)))
            self.end_headers()
            self.wfile.write(data)
    class Fixture(BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass
        def do_CONNECT(self):
            if self.path != name+":443":
                self.send_error(403)
                return
            self.send_response(200)
            self.end_headers()
            with ctx.wrap_socket(self.connection,server_side=True) as conn:
                Count(conn, self.client_address,self.server)
    server=ThreadingHTTPServer(("127.0.0.1",0),Fixture)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    return {"HTTPS_PROXY":f"http://127.0.0.1:{server.server_port}","NO_PROXY":"localhost,127.0.0.1","SSL_CERT_FILE":str(pem)}
