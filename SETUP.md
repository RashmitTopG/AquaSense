# Set up AquaSense on another computer

Every command you need, in order. It takes about 5 minutes, most of it downloading packages (about 150 MB).

**What you get:** the web app, the rules engine, the CPCB dataset and the trained dissolved-oxygen model (`colab_oxygen_model/do_model.joblib`), all from GitHub. No API keys are needed.

**What does not come with it:** your local database (`data/aquasense.sqlite`), which holds your watchlist, river history and field samples. The new computer starts with a fresh one and fills it automatically. To bring your data across, see step 6.

---

## 1. Install the tools (once per computer)

You need **Git** and **Python 3.10 to 3.13**. Python 3.14 won't work yet: the oxygen model needs scikit-learn 1.6.1, which has no 3.14 build.

**macOS**
```bash
xcode-select --install
```
That installs Git. Then install Python 3.12 from https://www.python.org/downloads/ or, with Homebrew:
```bash
brew install python@3.12
```

**Windows**
1. Install Git from https://git-scm.com/download/win (the default options are fine).
2. Install Python 3.12 from https://www.python.org/downloads/. **Tick "Add python.exe to PATH"** on the first screen.

**Linux (Ubuntu/Debian)**
```bash
sudo apt update && sudo apt install -y git python3 python3-venv python3-pip
```

Check both are installed:
```bash
git --version
python3 --version
```
On Windows, use `py --version` instead of `python3 --version`.

## 2. Download the project

```bash
git clone https://github.com/RashmitTopG/AquaSense.git
cd AquaSense
```

If the repository is private, Git asks you to sign in. Use your GitHub username and a **personal access token** as the password (GitHub → Settings → Developer settings → Personal access tokens). Your normal password won't work.

## 3. Install everything (one command)

**macOS / Linux**
```bash
bash scripts/setup.sh
```

**Windows (PowerShell)**
```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
```

The script:
1. finds a suitable Python;
2. creates a private environment in `.venv`;
3. installs FastAPI, uvicorn, scikit-learn 1.6.1, pandas and joblib;
4. runs the tests;
5. checks the oxygen model loads.

It should end with:
```
Ran 69 tests ... OK
Oxygen model: loaded
Setup done.
```

<details><summary>Prefer to type the steps yourself? The same thing by hand</summary>

**macOS / Linux**
```bash
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m unittest discover -s tests
```

**Windows**
```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m unittest discover -s tests
```
</details>

## 4. Run the app

**macOS / Linux**
```bash
make run
```
If `make` isn't available:
```bash
.venv/bin/uvicorn aquasense.api.app:app --reload
```

**Windows**
```powershell
.venv\Scripts\uvicorn.exe aquasense.api.app:app --reload
```

Then open **http://127.0.0.1:8000** in your browser. The interactive API docs are at http://127.0.0.1:8000/docs.

The first load takes a little longer while the 18 featured rivers are fetched. Stop the app with **Ctrl + C**.

## 5. Check it works

With the app running, open a second terminal in the same folder and run:
```bash
curl http://127.0.0.1:8000/api/health
curl http://127.0.0.1:8000/api/oxygen/model
```
The first should say `"ok":true`. The second should say `"available":true`.

On Windows PowerShell, use `curl.exe` instead of `curl`.

To see the oxygen estimate in the app:
1. Open **🧪 My sampling** → **＋ Add a sampling site**.
2. Add a sample with **BOD, water temperature and pH**.
3. The site page then shows an **Oxygen estimate** card.

## 6. Optional: bring your data from the first computer

Copy this file from the old computer to the same place on the new one, **with the app stopped on both**:
```
AquaSense/data/aquasense.sqlite
```
Copy `data/photos/` too if you attached photos to field samples.

## 7. Get later updates

On the computer you work on, save and upload your changes:
```bash
git add -A && git commit -m "describe the change" && git push
```

On the other computer, download them:
```bash
git pull
bash scripts/setup.sh
```
Re-running the setup script is only needed if `requirements.txt` changed. On Windows, run `scripts\setup.ps1` instead.

## 8. Optional: retrain the oxygen model in Google Colab

1. Upload `colab_oxygen_model/train_do_model.py` and `colab_oxygen_model/cpcb_river_quality.csv` to a Colab notebook.
2. Run:
   ```python
   !python train_do_model.py
   ```
3. Check Colab's scikit-learn version:
   ```python
   import sklearn; print(sklearn.__version__)
   ```
4. Download `do_model.joblib` and `metrics.json` into `colab_oxygen_model/`.
5. **If the version isn't 1.6.1,** change `scikit-learn==1.6.1` in `requirements.txt` to that version and re-run the setup script. Otherwise the model won't load.

See [colab_oxygen_model/README.md](colab_oxygen_model/README.md) for details.

## Troubleshooting

| Problem | Fix |
|---|---|
| `Need Python 3.10 to 3.13` | Install Python 3.12 (step 1) and run the setup script again |
| `Oxygen model: NOT loaded: ML packages not installed` | Re-run the setup script, or `.venv/bin/python -m pip install -r requirements.txt` |
| `Oxygen model: NOT loaded: model file not found` | `git pull`. The file is `colab_oxygen_model/do_model.joblib` |
| A warning about an inconsistent scikit-learn version | The model was saved with a different version: see step 8, point 5 |
| `address already in use` / port 8000 busy | Another copy is running. Stop it, or use another port: `.venv/bin/uvicorn aquasense.api.app:app --port 8001` |
| Windows: "running scripts is disabled" | Use the `powershell -ExecutionPolicy Bypass -File ...` form shown in step 3 |
| The map or river data doesn't load | The app needs internet for map tiles and the public data APIs (Open-Meteo, GloFAS, USGS) |
