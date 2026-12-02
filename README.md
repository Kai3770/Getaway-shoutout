# Fluchtfieber 🚁

Ein wackeliges LAN-Multiplayer-Hüpf-und-Ballerspiel im Stil von *Getaway Shootout*: Bis zu 8 Fahrer (Menschen + Bots)
hüpfen um die Wette zum Fluchtfahrzeug und schießen sich dabei gegenseitig von den Dächern.

## Starten
```
pip install -r requirements.txt
python app.py
```
Windows: einfach `start.bat` doppelklicken. Dann im Browser `http://localhost:5000` öffnen –
die anderen im gleichen WLAN nehmen die angezeigte LAN-Adresse.

## Steuerung
Du kannst nicht laufen, nur **hüpfen** – wie im Original: Sprungtaste **halten** = die Figur kippt in diese
Richtung, **loslassen** = sie springt dorthin, wohin ihr Körper zeigt. Kurz tippen = hoch, länger halten = flach und weit
(bei etwa 55° Neigung ist Schluss, sie kippt nicht um). Waffen sind **tödlich**: Wer getroffen wird, fliegt als Ragdoll weg und startet am letzten
Checkpoint neu (der Schild schützt). Jeder Abschuss bringt Münzen.

Bis zu 3 Spieler an einer Tastatur (beim Beitreten auswählen):

| Aktion | Spieler 1 | Spieler 2 | Spieler 3 |
|---|---|---|---|
| Sprung links | W | I | ← (oder Num 4) |
| Sprung rechts | E | O | → (oder Num 6) |
| Waffe / Power-up | R | P | ↑ (oder Num 8) |

Controller: LB/LT links, RB/RT rechts, A Waffe. Geschossen wird dorthin, wohin die Figur gerade kippt.

## Inhalt
- 9 Strecken: Über den Dächern (Hubschrauber), Wüstencanyon (Fluchtauto), Baustelle (Hubschrauber, Abrissbirne),
  Güterzug (Lok), Hafen (Boot), Gipfelsturm (Flugzeug), Bergwerk (Lore),
  **Wolkenkratzer** (mit dem Bus über die Baugrube, Außenfahrstuhl nach oben, Abrissbirne, Gerüst aufs Dach) und
  **Bankraub** (aus dem Tresor per Fahrstuhl nach oben, Sicherheitstür, Kronleuchter, Treppenhaus aufs Dach)
- 10 Waffen: Pistole, Revolver, Maschinenpistole, Minigun, Schrotflinte, Scharfschützengewehr,
  Laserkanone (schießt durch mehrere Gegner), Raketenwerfer, Granatwerfer, Bombe
- 4 Power-ups: Schild, Raketenstiefel, Jetpack, Schwerelos
- 12 Figuren mit Start-Item, freischaltbar mit Münzen (pro Runde, Rundensieg, Matchsieg)
- Checkpoints, Bots in 3 Stufen, Bestenliste, Profile werden in `profiles.json` gespeichert

## Technik
Flask + Flask-SocketIO, der Server simuliert mit 60 Hz (`game.py`), der Browser zeichnet nur (`static/js/game.js`).
Tests: `python -m pytest tests`.
