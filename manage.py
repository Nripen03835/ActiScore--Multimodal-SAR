import os
from flask.cli import FlaskGroup
from app import create_app, db
from config import config


def create_cli_app():
    config_name = os.environ.get('FLASK_CONFIG') or 'development'
    return create_app(config.get(config_name, config['default']))


cli = FlaskGroup(create_app=create_cli_app)

if __name__ == '__main__':
    cli()
