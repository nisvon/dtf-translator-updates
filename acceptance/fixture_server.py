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


def launch(directory, events, review_error=False):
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
        def do_GET(self):
            if self.path == "/v1/models":
                events.append("model_list_forbidden")
                print("Simulating restricted model list access", flush=True)
                self.send_error(403)
                return
            self.send_error(404)
        def do_POST(self):
            if self.headers.get("Authorization") != "Bearer sk-local-offline-example":
                self.send_error(403)
                return
            body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            if self.path == "/v1/responses/input_tokens":
                events.append("count_accepted" if body["input"] == "Test" else "document_count")
                result = {"object": "response.input_tokens", "input_tokens": 3 if body["input"] == "Test" else 2000}
            elif self.path == "/v1/responses":
                fields = body["text"]["format"].get("schema", {}).get("properties", {})
                prompt = body["input"][0]["content"][0]["text"]
                if review_error and "Focused context review v2" in prompt:
                    assert "p001-b0001" in prompt
                    payload = {"translations": [{"id": "p001-b0001", "text": "Vand rodklumpen, før træet plantes."}]}
                    events.append("offline_focused")
                elif "translations" in fields:
                    ids = fields["translations"]["items"]["properties"]["id"]["enum"]
                    assert ids == ["p001-b0000", "p001-b0001"]
                    assert "Water the root ball" in body["input"][0]["content"][0]["text"]
                    # Only these two rows from the one-page fixture are supported.
                    payload = {"translations": [
                        {"id": ids[0], "text": "Træplantning"},
                        {"id": ids[1], "text": "Vand <b1>rodklumpen</b1>, før træet plantes."}]}
                    events.append("offline_translation")
                elif "more_issues" in fields:
                    payload = {"corrections": [], "uncertainties": [], "more_issues": False}
                    if review_error and "p001-b0001" in prompt:
                        payload["corrections"] = [{"id": "p001-b0001", "text": "Vand rodklumpen 72 gange.",
                                                   "reason": "Synthetic correction introducing an incorrect number"}]
                        events.append("fixture_incorrect_number")
                    events.append("offline_review")
                else:
                    self.send_error(400)
                    return
                result = {"id": "resp_fixture_" + str(len(events)), "status": "completed",
                          "output": [{"type": "message", "content": [
                              {"type": "output_text", "text": json.dumps(payload)}]}],
                          "usage": {"input_tokens": 2000, "output_tokens": 120}}
            else:
                self.send_error(404)
                return
            print("Local test fixture:", events[-1], flush=True)
            data = json.dumps(result).encode()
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
