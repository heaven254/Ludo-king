# Classic Ludo

Four-colour Ludo with six modes (Classic, 5-minute high score, Loser wins, King Ludo, Sudden death, Bounty).

- Plays against the CPU or on one device with no connection, once the page has loaded one time.
- Installs like an app from the browser menu (Add to Home screen / Install).
- Online rooms: one player creates a room, shares the 5-letter code, friends join.

## Put it on Render (GitHub web interface)

1. On GitHub, create a new repository and use **Add file > Upload files** to upload everything in this folder, keeping the `static` folder.
2. On Render, choose **New > Web Service**, connect the repository.
3. Use these settings (or let `render.yaml` fill them in):
   - Build command: `pip install -r requirements.txt`
   - Start command: `gunicorn -w 1 --threads 100 -b 0.0.0.0:$PORT app:app`
4. Open the URL Render gives you. Rooms need the server, so keep the workers at 1.

## Notes

- Rooms live in the server's memory and are removed when the host leaves or after 6 hours. A restart clears them.
- On Render's free plan the service sleeps when idle, so the first online connection after a quiet spell can take about a minute. Games against the CPU are not affected.
- Run locally: `pip install -r requirements.txt` then `python app.py`, and open http://localhost:5000
