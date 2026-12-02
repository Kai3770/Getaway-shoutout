# Fluchtfieber 🚁

Ein wackeliges LAN-Multiplayer-Hüpf-und-Ballerspiel im Stil von *Getaway Shootout*: Bis zu 6 Fahrer (Menschen + Bots)
hüpfen um die Wette zum Fluchtfahrzeug und schießen sich dabei gegenseitig von den Dächern.

## Starten
```
pip install -r requirements.txt
python app.py
```
Windows: einfach `start.bat` doppelklicken. Dann im Browser `http://localhost:5000` öffnen –
die anderen im gleichen WLAN nehmen die angezeigte LAN-Adresse.

## Steuerung
Du kannst nicht laufen, nur **hüpfen**. Taste halten = weiter springen.

| Aktion | Spieler 1 | Spieler 2 (gleiche Tastatur) |
|---|---|---|
| Sprung links | W / A | I / ← |
| Sprung rechts | E / D | O / → |
| Waffe / Power-up | R / Leertaste | P / ↑ |

Controller: LB/LT links, RB/RT rechts, A Waffe. Geschossen wird dorthin, wohin die Figur gerade kippt.

## Inhalt
- 4 Strecken: Über den Dächern (Hubschrauber), Wüstencanyon (Fluchtauto), Baustelle (Hubschrauber, bewegliche Plattformen), Güterzug (Lok)
- 8 Items aus Kisten: Pistole, Schrotflinte, Scharfschützengewehr, Raketenwerfer, Minigun, Bombe, Schild, Raketenstiefel
- 9 Figuren mit Start-Item, freischaltbar mit Münzen (pro Runde, Rundensieg, Matchsieg)
- Checkpoints, Bots in 3 Stufen, Bestenliste, Profile werden in `profiles.json` gespeichert

## Technik
Flask + Flask-SocketIO, der Server simuliert mit 60 Hz (`game.py`), der Browser zeichnet nur (`static/js/game.js`).
Tests: `python -m pytest tests`.
