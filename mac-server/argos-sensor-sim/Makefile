PYTHON ?= python3

.PHONY: test install publish-deps
test:
	$(PYTHON) -m unittest discover -s tests -v

install:
	sh install.sh

publish-deps:
	$(PYTHON) -m venv .venv
	.venv/bin/python -m pip install -r requirements.txt
