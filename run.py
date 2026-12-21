from app import create_app

app = create_app()

if __name__ == "__main__":
    # use_reloader=False : le planificateur ne doit être lancé qu'une fois
    app.run(host="127.0.0.1", port=5000, debug=False, use_reloader=False)
