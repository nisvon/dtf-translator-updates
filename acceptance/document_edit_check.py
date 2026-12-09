"""Operate the document-wide control in the actual installed Windows WebView."""
import json
import sqlite3

import fitz


def check_document_edits(page, profile):
    def selected_pdf():
        version = page.js("document.querySelector('#review-version').value")
        with sqlite3.connect(profile / "jobs.sqlite3") as db:
            job, content = db.execute("SELECT job_id,content_id FROM review_history WHERE id=?", (version,)).fetchone()
        return profile / 'jobs' / job / 'review' / 'versions' / content / 'processor' / 'diagnostic.pdf'

    def enter(instruction):
        page.js("(()=>{const e=document.querySelector('#review-document-message');e.value="
                + json.dumps(instruction) + ";e.dispatchEvent(new Event('input',{bubbles:true}));})()")
        page.click('#review-document-preview')

    def replace(number, remember):
        enter("Erstat »plantning« med »plantemetode«")
        page.wait("!document.querySelector('#review-document-result').hidden && "
                  "!document.querySelector('#review-document-apply').disabled", 'No apply button')
        assert "Side 1" in page.js("document.querySelector('#review-document-pages').innerText")
        assert "plantemetode" in page.js("document.querySelector('#review-document-pages').innerText")
        if page.js("document.querySelector('#review-document-remember').checked") != remember:
            page.click('#review-document-remember')
        page.click('#review-document-apply')
        await_version(number)
        with fitz.open(selected_pdf()) as pdf:
            assert 'plantemetode' in pdf[0].get_text()

    def await_version(number):
        page.wait(f"document.querySelectorAll('#review-version option').length === {number} && "
                  "!document.querySelector('#review-document-message').disabled", "New version not visible")

    saved = selected_pdf().read_bytes()
    generation = page.js("document.querySelectorAll('#review-version option').length")
    enter("Erstat »DetteOrdFindesIngenSteder« med »test«")
    page.wait("document.querySelector('#review-document-status').innerText.includes('0 ændringer')", 'Zero-match response missing')
    assert page.js("document.querySelector('#review-document-result').hidden")
    replace(generation + 1, False)
    page.click('#review-undo')
    await_version(generation + 2)
    assert selected_pdf().read_bytes() == saved
    replace(generation + 3, True)
    page.click('#review-document-rules summary')
    page.wait("document.querySelector('#review-document-rule-list')?.innerText.includes('plantemetode')", 'Saved rule missing')
    page.click('#review-document-rule-list button')
    page.wait("document.querySelector('#review-document-rule-status').innerText.includes('ingen gemte regler')", 'Rule removal failed')
    print("Document edit with preview, both remember choices, exact Undo and rule removal verified",flush=True)
