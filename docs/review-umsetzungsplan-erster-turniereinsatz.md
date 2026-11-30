# Review des Umsetzungsplans nach dem ersten Turniereinsatz

30.11.2026. Geprüft wurde der [Umsetzungsplan](umsetzungsplan-erster-turniereinsatz.md)
auf Basis von `3f02774` mit den nachgetragenen Festlegungen zur
Pool-Wertung und zum Arbeitsablauf. Die Zeilenangaben beziehen sich auf
diesen Prüfstand.

Nach dem Review wurde der [Plan](umsetzungsplan-erster-turniereinsatz.md)
fortgeschrieben. Das System ist ab erstem Start oder erster Wertung fest.
Vollständigkeit und manueller Abschluss sind getrennt. Korrekturen laufen
über die gewöhnliche Ergebniseingabe. Zuordnungswünsche können innerhalb
der bestehenden Toleranz auch die Wahl zwischen zulässigen Startklassen
beeinflussen. Die unten aufgeführten Vorschläge dokumentieren den Stand
des Reviews vor diesen Entscheidungen.

## Ergebnis

Der Plan deckt die gemeldeten Probleme ab. Fensterlayout und
Übersichtsdarstellung haben nachvollziehbare Abnahmekriterien. Vor der
Umsetzung der Wertung fehlen verbindliche Entscheidungen zum Speichern von
Sonderergebnissen, zum Regelsatzwechsel und zum Abschluss bestehender
Pools. Der Zuordnungswunsch braucht einen eigenen Planungsabschnitt mit
einem konkreten Optimierungsziel und einem Rechenzeitnachweis.

Die drei bestätigten Leitplanken bleiben die Voreinstellung nach der
niedrigsten tatsächlichen Startklasse, die manuelle Wahl je Pool und die
Übernahme des gemeldeten Ausgangs samt beider Wertungen. Die folgenden
Vorschläge präzisieren die offenen Folgen dieser Entscheidungen.

## Befunde und vorgeschlagene Planänderungen

### A. Ergebniserfassung und Sonderfälle

**Blockiert das Wertungspaket.** Im Plan stehen beabsichtigte Beispiele,
historische Verbandsregeln und offene Vorbelegungen zusammen. Die App
braucht eine eindeutige Eingaberegel für Meldungen wie `7:2` oder einen
bestätigten Wert oberhalb von 8. Bisher prüft `FightResult.validate`
global `0/5/7/10`. Für einige Gründe verlangt es fest 10.
[domain.py](../src/stadtmeisterschaft/domain.py#L52)

Den normalen Eingabebereich und den Bereich für gemeldete Kinderwertungen
ausdrücklich festlegen. Vorschlag für die Kinderwertung ist, beide
gemeldeten ganzzahligen Werte zu erfassen. Werte über 8 sollten vor dem
Speichern erkennbar sein und bewusst übernommen werden können. Der
Kampfausgang wird separat gewählt. Die App braucht dafür keine Zählung
einzelner Techniken und keine Entscheidung über Yuko, Haltegriffe oder
Strafen. Einen Beispielsatz vom Eingabefeld über die Auswertung bis zum PDF
führen. Bei `4:4` mit gemeldetem Sieg lauten die Tabellenpunkte nach
heutiger Projektwertung `2:0`. Bei `4:4` mit Remis lauten sie `1:1`.

Eine kleine Tabelle soll je Ergebnisgrund die Vorbelegung,
Überschreibbarkeit und Tabellenpunkte festhalten. Bei Aufgabe behält
das aufgebende Kind seine Unterbewertung und erhält null Tabellenpunkte.
Für die Sieger-Vorbelegung ist 4 im Kindersystem vorgeschlagen. Das ist
ein anderer Fall als `8:0` für einen kampflosen Sieg. Den bestehenden
Ablauf für Nichtantritt, Rückzug, Disqualifikation und beidseitige
Sonderfälle abgleichen, einschließlich der bestehenden Korrektursperren.
[Fachregeln](fachregeln.md)

### B. Systemwahl vor der ersten Speicherung und bei Systemwechsel

**Blockiert das Wertungspaket.** Eine erste Wertung kann schon bei
Poolplanung, Verschieben oder einer Teilnehmerstatusänderung entstehen.
Rückzug und Disqualifikation können mehrere Pools gleichzeitig betreffen.
In überlappenden Altersklassen ist die vom Planer vorgeschlagene Klasse
nicht zwingend die tatsächlich gewählte Klasse.
[Poolplanung](../src/stadtmeisterschaft/pool_planning.py) ·
[Statuswertungen](../src/stadtmeisterschaft/domain.py#L561)

Eindeutige Klassenzuordnungen aus der Planung übernehmen. Wenn die Auswahl
verschiedene Wertungssysteme ergeben kann, braucht der betreffende Pool
vor der ersten Wertung eine bestätigte Klasse oder eine bewusste
Systemwahl. Der Plan muss entscheiden, wie diese Auswahl bei einer
globalen Statusänderung für alle betroffenen Pools angezeigt und
zusammen gespeichert wird. Die vorhandene Speichertransaktion eignet
sich dafür. Abbruch und Speicherfehler lassen alle betroffenen Pools
unverändert.

Für die Umsetzung die konkreten Snapshot-Felder, ihre Vorgaben und den
Umgang mit umbenannten oder entfernten Altersklassen dokumentieren.
Die Freundschaftssuche übernimmt derzeit Teilnehmer-IDs. Die Anzeige
leitet die Klasse zum Teil aus dem aktuellen regulären Pool ab. Die
bestätigte Startklasse muss auch über diese Wege konsistent bleiben.
[Freundschaftspools](../src/stadtmeisterschaft/friendship.py) ·
[Planungsdetails](../src/stadtmeisterschaft/ui/planning_details.py)

Beim späteren Wechsel manuelle Ergebnisse anhand der Kampfliste prüfen
und automatische Ergebnisse aus ihrem gespeicherten Grund nach den
gewählten Regeln neu bilden. System und Ergebnisse gemeinsam übernehmen.
Für die Oberfläche beide Angaben vorsehen, beispielsweise
„Niedrigste Startklasse U8 · Normales System (manuell)“.

### C. Abschluss, Altbestand und Druckstand

**Blockiert die automatische Übernahme von Altbeständen.** Ein Pool kann
vollständig erfasst sein und dennoch fachlich überprüft werden müssen.
Das betrifft alte Zahlen und nachträgliche Änderungen der
Platzberechtigung. Die bestehenden Regeln unterscheiden bereits
Vollständigkeit und ausdrücklichen Abschluss.
[Fachregeln](fachregeln.md) · [Poolzustände](../src/stadtmeisterschaft/domain.py#L144)

Eine kurze Übergangstabelle soll offene, gestartete, abgeschlossene
und erneut zu prüfende Pools abdecken. Besonders wichtig sind ein
vollständiger Altpool ohne ursprünglichen Kampfzettel, ein Zweierpool mit
erneut erforderlichem dritten Kampf und eine Statusänderung, die zugleich
einen Pflichtkampf und eine erneute Bestätigung auslöst. Vorschlag ist,
Altwerte beim Laden unverändert zu lassen und bei fachlich zu prüfenden
Pools den Prüfgrund zu zeigen. Eine ausdrücklich erforderliche Bestätigung
sollte auch nach dem Nachtragen fehlender Kämpfe bestehen bleiben.

Zwei vorhandene Bedienwege brauchen eigene Prüffälle. In einer
kombinierten Speicheraktion verarbeitet der Pooldialog zuerst Ergebnisse
und dann die Statusänderung. Der Abschluss muss aus dem Zustand vor der
gesamten Aktion und dem endgültigen Ergebnis folgen, damit ein Pool
nicht innerhalb derselben Aktion versehentlich als erneut geöffnet gilt.
Außerdem darf der automatische Abschluss die Vorab-Abmeldung aus einem
Pool mit ausschließlich automatischen Rückzugswertungen nicht
unbeabsichtigt sperren.

Für den Druckstand prüfen, ob der Inhaltsvergleich bei der ersten
Speicherung nach einer Migration die alte und neue Darstellung
unterscheiden kann. Wenn beide Snapshots schon migriert geladen werden,
kann eine neue Regelsatzangabe sonst dieselbe Standnummer wie der alte
Ausdruck tragen. Einen Altpool mit alter und neuer Anzeige prüfen. Ein
zweites Speichern ohne Inhaltsänderung darf die Nummer nicht erneut
erhöhen. [Speicherlogik](../src/stadtmeisterschaft/storage.py)

### D. Zuordnungswunsch und Rechenzeit

**Blockiert das Paket für Zuordnungswünsche.** Bei einer gemeinsamen
Altersklasse beschränkt der heutige Planer die Suche auf benachbarte
Gewichte. Beispiel mit vier Kindern bei 28, 29, 30 und 31 kg und den
abwechselnden Wünschen „leichter“, „schwerer“, „leichter“, „schwerer“.
Die benachbarten Paare 28/29 und 30/31 erfüllen keinen Wunsch. Die
zulässigen Paare 28/30 und 29/31 erfüllen zwei. [Poolplanung](../src/stadtmeisterschaft/pool_planning.py#L58)

Im Plan ausdrücklich entscheiden, ob und wie viel größere Gewichtsspanne
eine bessere Wunscherfüllung rechtfertigt. Vorrang für die bestehenden
harten Grenzen und das Vermeiden zusätzlicher Einzelpools beibehalten.
Die heutige Einteilung ohne Wünsche als Regression prüfen. Ein dichter
Fall mit 100 Kindern muss zeigen, ob eine Suche mit erweitertem Suchraum
unter dem bestehenden Rechenlimit bleibt. Bei Abbruch bleibt die bisherige
Einteilung erhalten. Ebenfalls festlegen, wie jeder der beiden
bestehenden Importwege einen Zuordnungswunsch eindeutig einem Kind
zuordnet. Zusätzliche Meldelisten verwenden die vorhandenen fünf
Abgleichsfelder. Beim erneuten Einlesen von `teilnehmer.ods` richtet
sich die Zuordnung nach der bekannten ID. Neue Kinder starten mit
„Ausgewogen“. Der Wunsch bleibt im internen Turnierstand. [Importabgleich](../src/stadtmeisterschaft/participant_import.py) ·
[Prüf- und Laufzeitregeln](entwicklung.md)

### E. Lieferumfang, Alternativen und Prüfablauf

**Wichtige Planergänzung.** Die geprüften Alternativen kurz mit der
Folge für den Betrieb begründen. Sinnvolle Vergleiche sind
Endergebniseingabe gegenüber Erfassung einzelner Aktionen,
papiergestützte Korrektur gegenüber Umrechnung historischer Zahlen und
abwägbare Zuordnungswünsche gegenüber einer harten Planungsbedingung.
Der Plan soll den aktuellen Entscheidungsstand der Zuordnungswünsche
bereits im Einstieg nennen.

Für jedes Paket die betroffenen Dateien und vorhandenen Tests ergänzen
und einen eigenen Abnahmepunkt setzen. Ein sinnvoller Ablauf ist
Fensterlayout, Wertung mit Bestandsdaten, Poolstatus und Kacheln sowie
Zuordnungswünsche. Das Layout kann unabhängig vom Ergebnisvertrag geprüft
werden. Der Code für Status und Druck baut auf der beschlossenen Wertung
auf. Je Paket folgt nach der Implementierung eine getrennte Prüfung,
gegebenenfalls Nacharbeit und ein eigener Commit. Die abschließende
Abnahme durch den Nutzer fasst die Pakete gemeinsam zusammen.

Ergänzend den bestehenden Paket-Smoketest prüfen. Sein U11-Beispiel
legt derzeit normale Unterbewertungen an und schließt ausdrücklich ab.
Beim Wechsel der Voreinstellung kann er deshalb unabhängig von der
Oberfläche brechen. Auch die Einordnung von „Noch ohne Pool“, die
Filterkombination beim Öffnen eines Suchtreffers und die Reihenfolge
bei geteilten Plätzen gehören in die Kachelabnahme.
[Paket-Smoketest](../src/stadtmeisterschaft/smoke.py)

Beim Fensterlayout den vorhandenen Scrollbereich des Pooldialogs
weiterverwenden. Vorab festlegen, ob F11 sowohl im Hauptfenster als auch
im modalen Pooldialog wirken soll. Die Sichtprüfung muss tatsächlich
erreichbare Aktionen und die Rückkehr aus Vollbild bei kleinem
Arbeitsbereich und erhöhter Skalierung zeigen.
[Pooldialog](../src/stadtmeisterschaft/ui/pool_page.py#L90)

## Nachvollziehbarkeit der Befunde

| EGM-Stufe | Geprüfter Bereich | Befunde |
| --- | --- | --- |
| 5 – Gesamtarchitektur | Wiederverwendung des bestehenden Planers, Startklasse, automatische Statuswertungen, Scrollbereich | B, D, E |
| 6 – Verständlichkeit | Abgrenzung der Wertungen, Anzeigen, Altstand, Wiederöffnung, Wiedererkennung beim Import | A, B, C, D |
| 7 – Designkritik | Design, Aufbau und Text, einschließlich Alternativen und Laufzeitrisiko | A, B, C, D, E |
| 8 – Zwischenprüfung der Architektur | Atomare Statusänderung, Altstand, Druckstand und Planer-Suchraum | B, C, D |
| 9 – Umsetzungsreife | Konkrete Daten- und Speicherpfade, Zustandswechsel, Dateigrenzen und Abnahme | A, B, C, D, E |

Die Reviewer arbeiteten in neuen Kontexten anhand des Plans und der
lokalen Projektunterlagen. Stufe 6 las nur den Plan und ihre
Rollenbeschreibung. Die im Plan verlinkten externen Quellen wurden in
diesem Review nicht erneut geprüft. Die Befunde sind Vorschläge zur
Überarbeitung des Plans. Anwendungscode und Turnierdaten wurden für
diesen Review nicht verändert.
