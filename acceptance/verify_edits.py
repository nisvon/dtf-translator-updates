"""User-visible Undo and word-style checks for the installed Windows editor."""
import sqlite3
import fitz


def format_selection(page):
    field="document.querySelector('#layout-text')"
    def select():
        page.js(f"{field}.focus(); {field}.setSelectionRange(0,'Kontrol'.length); {field}.dispatchEvent(new Event('select'))")
    select()
    page.click("[data-layout-word-style='bold']")
    page.click("#layout-undo")
    assert page.js(field+'.value')=='Kontrol af plantning'
    select()
    page.click("[data-layout-word-style='light']")


def document_fonts(file):
    with fitz.open(file) as pdf:
        return [(" ".join(s["text"].split()),s["font"].lower()) for block in pdf[0].get_text("dict")["blocks"]
                for line in block.get("lines",[]) for s in line["spans"] if s["text"].strip()]


def check_heading(file, style, ending="af plantning"):
    spans=document_fonts(file)
    assert any(s=='Kontrol' and style in f for s,f in spans),spans
    assert any(ending in s and 'light' not in f and 'bold' not in f for s,f in spans),spans
    return spans


def check_chat_undo(page,profile):
    def selected_pdf():
        version=page.js("document.querySelector('#review-version').value")
        with sqlite3.connect(profile/"jobs.sqlite3") as db:
            job,content=db.execute("select job_id,content_id from review_history where id=?", (version,)).fetchone()
        paths=list(profile.glob(f"jobs/{job}/review/versions/{content}/processor/diagnostic.pdf"))
        assert len(paths)==1
        return paths[0]
    prior=selected_pdf()
    check_heading(prior,'light')
    generation=page.js("document.querySelectorAll('#review-version option').length")
    page.js("(()=>{const e=document.querySelector('#review-message');e.value='Gør ordet »Kontrol« fedt';e.dispatchEvent(new Event('input',{bubbles:true}));})()")
    page.click("#review-send")
    def next_version(number):
        page.wait(f"document.querySelectorAll('#review-version option').length==={number} && !document.querySelector('#review-send').disabled", "Chat version was not saved",65)
    next_version(generation+1)
    check_heading(selected_pdf(),'bold')
    page.click('#review-undo')
    next_version(generation+2)
    restored=selected_pdf()
    assert restored.read_bytes()==prior.read_bytes(),"Undo did not restore the prior saved PDF"
    check_heading(restored,'light')
    print("Word formatting, unsaved undo and chat undo verified",flush=True)
