"""Preserve only synthetic job state if the live run fails after translation."""
import io
import os
import sqlite3
import zipfile
from pathlib import Path


def save(root, destination):
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    jobs=root/"jobs"
    if not jobs.is_dir() or not list(jobs.glob("*/source.pdf")):
        return
    if sum(f.stat().st_size for f in jobs.rglob("*") if f.is_file())>50_000_000:
        raise ValueError("Unexpected job size")
    buffer=io.BytesIO()
    with zipfile.ZipFile(buffer,"w",zipfile.ZIP_DEFLATED) as z:
        with sqlite3.connect(root/"jobs.sqlite3") as db:
            snapshot=sqlite3.connect(":memory:")
            db.backup(snapshot)
            z.writestr("jobs.sqlite3",snapshot.serialize())
            snapshot.close()
        for f in jobs.rglob("*"):
            if f.is_file() and not f.is_symlink() and f.suffix not in (".lock",".part"):
                z.write(f,f.relative_to(root))
    public=serialization.load_pem_public_key(Path(__file__).with_name("recovery-public.pem").read_bytes())
    key=AESGCM.generate_key(256)
    nonce=os.urandom(12)
    header=public.encrypt(key,padding.OAEP(mgf=padding.MGF1(hashes.SHA256()),algorithm=hashes.SHA256(),label=None))
    destination.write_bytes(header+nonce+AESGCM(key).encrypt(nonce,buffer.getvalue(),header))
