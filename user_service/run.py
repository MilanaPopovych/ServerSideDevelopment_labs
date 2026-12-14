from app.grpc_server import start_grpc_server

from app import create_app

app = create_app()
grpc_server = start_grpc_server(app)

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)