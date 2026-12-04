# viva la vida - sign translator (Django + Google AI Edge MediaPipe)

## Sign model v2 (landmark features) - read this first

The browser now uses Google's MediaPipe **GestureRecognizer** (falls back to HandLandmarker) for the 21 landmarks, and `translator/static/translator/model/letters_lm.json`
(267 features -> MLP) for the letters. Google's own gesture label (Thumb_Up, ILoveYou, Victory) is only used as agreement evidence: it can relax the acceptance
gate for M/T/V when our model already chose the same label; it never overrides it. `?nogoogle=1` disables that.

Retrain: `python ml/train_viva.py` (about 30 s, uses `ml/data/viva_landmark_dataset.npz`, writes `letters_lm.json` and `ml/report_viva.txt`), then
`python ml/make_parity_fixture.py` and `node --test tests/js/*.test.mjs`.

Measured (see `ml/report_viva.txt`): 94.6% top-1 on 205 held-out hands of the 22 letter classes (+-3%), baseline SVM on the same hands 89.3%; 3.9% of 51 real non-class
hands falsely accepted; 0.1% of synthetic junk accepted. NOT measured: a different person or camera, left-handed users (hands in the dataset are ~94% one orientation;
mirror augmentation covers it, untested on real left hands), a live webcam, and the Google model files (no network where this was built). M/P/T: only 4 live
screenshots could be used to check the synthetic gestures (3/4 correct).

Not for use: `ml/extract_landmarks.py` (recovers joints from drawn skeletons; its fist-like letters did not hold up against real landmarks, so its output is not used),
`ml/train_letters.py` + `render.py` + `letters_mlp.json` (the old dot-map model, kept for rollback). `ml/train_landmarks.py` is the shared library of train_viva.py; its own
`main()` (blocked CV for datasets with capture order) has never been run end to end.

## Run (development)
    ../start.sh            (or ..\start.bat on Windows)      # makes a virtualenv, installs Django, runs `migrate`, starts the server
    # manual:  pip install -r requirements.txt && python manage.py migrate && python manage.py runserver 127.0.0.1:8000
Open **http://127.0.0.1:8000** (or localhost). The camera only works on localhost/HTTPS and needs internet for the MediaPipe files (cdn.jsdelivr.net, storage.googleapis.com).
`migrate` is required on a fresh folder: login, guest login and the camera page all use the database.

## Signs
26 slots, each with a phrase (`../SIGNS.md`, `../SIGNS.pdf`). 22 use the ASL handshape of their letter; **M = thumbs up, P = rock sign, T = I love you** are custom gestures
learned from live screenshots (`ml/data/custom/`), **S = both hands open and raised** (rule in `js/engine.js`). Hold a sign steady for 1.5 s to add its phrase.
J and Z are motion letters in ASL: only their static handshape is recognised (no trajectory tracking).

## How recognition works
MediaPipe HandLandmarker (2 hands, GPU -> CPU fallback) -> 21 landmarks -> `js/model.js` draws them as a bbox-normalised 32x32 dot map -> MLP (1024-256-128-26: 24 letters, M/P/T custom, plus a NONE class)
-> acceptance gate (confidence >= 0.7, margin to runner-up >= 0.4, entropy <= 0.4; thresholds are stored in the model JSON) -> `js/engine.js` (6 of the last 10 frames agree, held 1.5 s, needs a release to repeat).

## Training and audit (`ml/`)
    pip install -r ml/requirements-ml.txt
    python ml/train_letters.py --data <path>/Data --export        # audit + retrain; writes ml/report.txt, ml/confusion_matrix.csv, the browser model JSON
    # the run is long (~8 min): to run it in parts use --stage loo --fold 0..3, then --stage main --export
    python ml/make_parity_fixture.py                               # refresh tests/fixtures/parity.json after retraining
    python ml/build_signs.py && python ml/make_pdf.py              # regenerate signs.js / signs.py / SIGNS.md / SIGNS.pdf from ml/phrase_mappings_source.md
To improve M/P/T: add more live screenshots (landmark overlay visible) to `ml/data/custom/m_thumbs_up`, `p_horns`, `t_love` and retrain.

## Tests
    python manage.py test                                          # Django tests (auth, guest, progress API, CSRF, escaping, headers)
    python -m unittest discover -s tests -p "test_*.py" -v         # Django-free: static integrity, settings, middleware, ML (needs ml requirements)
    node --expose-gc --test tests/js/*.test.mjs                    # browser modules: camera pipeline, engine timing, model parity, sentence/speech
See `../AUDIT_REPORT.md` for what was actually run and what was NOT TESTED.

## Production (HTTPS)
    pip install -r requirements-prod.txt
    export DJANGO_DEBUG=0 DJANGO_SECRET_KEY=<long random> DJANGO_ALLOWED_HOSTS=your.domain DJANGO_CSRF_TRUSTED_ORIGINS=https://your.domain
    export DJANGO_BEHIND_PROXY=1        # only when a proxy/PaaS terminates TLS
    python manage.py migrate && python manage.py collectstatic --noinput && gunicorn vivalavida.wsgi
Production mode enforces HTTPS redirect, secure cookies and HSTS. The CSP header is **report-only** until verified in a browser with the camera.

## Limits
- ASL-letter accuracy (100 % on held-out images) comes from the same signers/backgrounds as the training images; unseen-user accuracy is NOT measured.
- M/P/T are learned from 3-4 screenshots of one user: expect weaker generalisation to other hands/cameras.
- Not tested with a real webcam, GPU/CPU delegates, or on a Chromebook; Django itself could not be run in the development sandbox.
