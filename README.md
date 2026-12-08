# DTF Oversætter

Installationsfiler og appopdateringer til Dansk Træplejeforening.

[Hent den nyeste udgave](https://github.com/nisvon/dtf-translator-updates/releases/latest)

- Windows: hent **DTF-Oversaetter-Windows-Setup.exe**.
- Mac med Apple Silicon og macOS 15.8.2 eller nyere: hent **DTF-Oversaetter-Mac.zip**.

Fra version 1.4.0 søger appen efter opdateringer ved opstart. Vælg Download
opdatering eller Senere. Download åbner i browseren. Afslut appen normalt,
før du installerer. Appen installerer ikke automatisk og ændrer ikke dine
færdige PDF-filer. Gemte dokumenter, indstillinger og nøglelager bruger samme
placering. Tag backup af hele dokumentprofilen med appen lukket.

Opdateringskontrollen kræver ikke GitHub-login og sender ingen dokumenter eller
API-nøgler. GitHub modtager almindelige forbindelsesoplysninger som IP-adresse.
Mac-appen i version 1.5.1 er signeret med Developer ID og notariseret af Apple. Windows-installeren er
usigneret og kræver WebView2 Runtime. Følg systemets normale godkendelsesproces.

Application source is maintained separately in a private repository. The
build workflow accepts an encrypted committed source snapshot, with a temporary
build-only decryption secret. Public repository files contain no customer data,
provider keys or private-repository access token. Standard public GitHub runners
are used; no hosted application server is required.
