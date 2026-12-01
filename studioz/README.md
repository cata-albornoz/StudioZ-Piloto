# Studio Z

1. `python -m venv venv` y activarlo, luego `pip install -r requirements.txt`
2. Copia `.env.example` a `.env` y completa los valores.
3. `python app.py` → http://127.0.0.1:5000  ·  Panel: http://127.0.0.1:5000/black-studioz
4. Pruebas: `python -m unittest discover -s tests -v`

Sin credenciales de Firebase, todo se guarda en la carpeta `data/` (modo local).
