# viva la vida – gesture translator (Django + Google AI Edge MediaPipe)

    pip install -r requirements.txt
    python manage.py migrate
    python manage.py runserver

Open http://localhost:8000 (camera needs localhost or HTTPS, plus internet for the CDN + hand model).

Pages
| URL | Page |
|---|---|
| `/` | ALWAYS opens the login page `/login/` (Login + Guest login) – also when already signed in, where it adds a "Continue to the app" button |
| `/home/` | The camera / translator page (needs sign-in) |
| `/api/gesture-predict/` | POST (login required): `{"hands": [[[x,y]*21], ...]}` in pixels of the mirrored frame (or `{"features": [84 numbers]}`) → `{sign_id, sign_name, word, emoji, confidence}` using the trained model (`ml/inference.py`) |
| `/login/`, `/signup/` | Django auth (username + password, min 6 chars) and **Guest login** (one tap, no password) |
| `/guest/` | POST only – creates a guest account and signs it in (7-day session, max 30 per IP per hour) |
| `/` | Home – live translation |
| `/practice/` | Practice – progress is saved to the account (guests: this browser) |
| `/dictionary/` | All 19 signs (🙌 uses two hands) |
| `/account/` | Name, learned signs, speech toggle, change password, reset progress, sign out |
| `/api/progress/` | JSON: learned sign ids only (login required) |

Guest sign-in
- "Guest login" creates a real Django user named `guest_xxxxxxxx` with an unusable password, so progress is saved on the server like any account.
- A guest can press **Create account** (menu or Account page): the SAME user gets a username + password, so learned signs are kept.
- A guest can still open `/login/` to sign in to an existing account. Leaving a guest session asks for confirmation (the guest cannot sign back in).
- Remove abandoned guests: `python manage.py clean_guests --days 30` (run it from cron/a scheduler). Tests: `python manage.py test`.

Layout: `translator/templates/translator/*.html`, `translator/static/translator/{css,js,img}`.
JS modules: `signs.js` (gestures), `engine.js` (recognition rules + 2 s hold), `camera.js` (HandLandmarker), one module per page.
The database (SQLite) stores accounts and learned sign ids only. Camera frames and landmarks never leave the browser.
When you add a sign in `signs.js`, add its id to `translator/signs.py` too.

Recognition
- `camera.js` mirrors the frame, runs MediaPipe **GestureRecognizer** (Google AI Edge `@mediapipe/tasks-vision`; its hand landmarks come from the same Hand Landmarker model as the official demo; official default confidence thresholds 0.5) (hand landmarks + Google's gesture classifier trained on real hands) for up to **2 hands** (21 landmarks + metric 3D world landmarks each) and smooths jitter for the gesture engine only. The on-screen skeleton is drawn like Google's official web demo: `DrawingUtils`, the library's `HAND_CONNECTIONS`, green connectors (#00FF00) and red landmarks (#FF0000), using the raw, unsmoothed landmarks.
- `engine.js` decides finger/thumb state from 3D joint angles (independent of camera angle/distance); on-screen landmarks give directions.
  Vulcan 🖖 = two finger pairs split apart; 🫲 = open hand sideways; 🙌 = two open upright hands held apart; 🤛 = a fist whose knuckles face the left of the screen (a right-facing fist is not a sign).
- Fusion (`fuseHand` in `engine.js`): Google's classifier knows 7 gestures (fist, thumbs up/down, victory, I-love-you, pointing up, open palm). When it is confident it confirms or vetoes the matching rule result; when the rules are unsure and it is very confident it supplies the answer. Other signs (pointing sideways/down, horns, call, three, four, vulcan, left hand, two-hand signs) rely on the rules.
- Trained model (`model.js` + `static/translator/model/gesture_mlp.json`; 2D landmark features only, depth is not used): a small neural network trained by `ml/train.py` on `ml/data/synthetic_landmarks.npz`. It is fused with the rules and Google's classifier: agreement keeps the sign, a confident disagreement becomes UNKNOWN, and a very confident model can fill in when the rules are unsure.
- When two hands are visible only the two-hand rules apply; otherwise a pose it is unsure about is UNKNOWN.
- A sign is accepted after 6 of the last 10 frames agree AND it is held 2 s (a hand dropout shorter than 0.4 s does not restart the hold); the same sign needs a release before it repeats.
- Add `?debug=1` to any page URL to overlay the live readings of all three methods on the camera view. On `/practice/?debug=1` a report table appears (per sign: how often rules / Google / trained model / combined were right); use *Copy report* to share it.
- Spurious second-hand detections no longer block single-hand signs: if the two hands are not a two-hand sign, each hand is read alone (a clearly larger hand wins over a smaller one).
- Checked against a simulated 3D hand model (random rotation, left/right hands, noise): single-hand frame accuracy ~99 % at 0.25 cm
  landmark noise; see ml/report.txt and the numbers in the chat summary.

Troubleshooting UNKNOWN: add `?debug=1` and read the `rule / google / mlp / fused` values; `&nogoogle=1` ignores Google's classifier and `&nomodel=1` ignores the trained model, so you can see which stage turns a sign into UNKNOWN (e.g. `/?debug=1&nomodel=1&nogoogle=1` = rules only).

Debug: open any camera page with `?debug=1` (for example `/?debug=1`) to overlay the live readings (finger states T/I/M/R/P, thumb and spread values, raw label).

Machine learning (`ml/`)
- `python ml/make_dataset.py` rebuilds the synthetic dataset (see `ml/DATASET.md`); `python ml/train.py` trains and exports the browser model + `ml/report.txt`.
- **On-device training (best way to get more accurate):** on `/collect/` record every sign 3+ times (both hands; one take = 40 frames) plus the `none` class, then press **Train on my recordings**. `static/translator/js/train.js` fine-tunes the shipped network on your samples in the browser (30-60 s, nothing leaves the device) with a small simulated replay set (`synthetic_replay.json`) so unrecorded signs do not drift. The new model is kept only if it scores at least as well as the default on a take it has not seen; it is stored in this browser (`localStorage`, key `vlv_user_model`) and used on every page. *Use default model* removes it; `?debug=1` shows `model: device|default`.
- `/collect/` (hidden page) records REAL landmark samples; export the JSON into `ml/data/real/` and run `python ml/train.py --real "data/real/*.json"`.
- `pip install -r ml/requirements-ml.txt` (numpy, scikit-learn) – separate from the Django requirements.

See `SIGNS.md` for the full list of signs and meanings.


## Trained 19-sign model (from the Viva-La-Vida dataset + model kit)
- Data: `ml/data/viva_19/*.csv` (2,280 rows, 120 per sign). Train / retrain: `cd ml && python train_viva19.py` (needs numpy, pandas, scikit-learn, joblib).
- The dataset has ONE template per sign and no "none" class, so training also uses the project's simulated hands (`handsim.py`: many hand shapes, rolls, noise and "none") plus augmentation (tilt, finger bend, jitter, aspect change).
- Features (`ml/viva19.py` = `static/translator/js/model.js`): 84 numbers, x/y only (the dataset's z is synthetic), relative to the right-most hand's wrist and divided by its palm size; the second hand is measured from the same wrist; a missing hand is zeros.
- Outputs: `static/translator/model/viva19_mlp.json` (runs in the browser, used live by the camera), `viva19_replay.json` (on-device fine-tuning), `ml/viva19_model.joblib` + `ml/labels.json` (Django endpoint), `ml/viva19_report.txt` (accuracy report).
- The browser model and scikit-learn agree on 300/300 test hands. The old 40-number model files (`gesture_mlp.json`, `synthetic_replay.json`) are no longer used.
- Models saved with `joblib` depend on the scikit-learn version; if loading fails after upgrading it, run `python train_viva19.py` again.
