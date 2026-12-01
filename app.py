import importlib
import os
from config import config

create_app = importlib.import_module('app').create_app

config_name = os.environ.get('FLASK_CONFIG') or 'development'
app = create_app(config.get(config_name, config['default']))

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=int(os.environ.get('PORT', 5000)))
