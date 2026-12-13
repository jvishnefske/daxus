.PHONY: test coverage lint clean fuzz

test:
	python -m pytest tests/ -v

coverage:
	python -m pytest tests/ --cov=daxus --cov-report=html --cov-report=xml

lint:
	python -m flake8 daxus/ tests/
	python -m mypy daxus/

# Run each atheris target for FUZZ_SECONDS (needs `pip install atheris`).
FUZZ_SECONDS ?= 60
fuzz:
	for t in decoders session; do \
		mkdir -p fuzz/work/$$t && \
		python fuzz/fuzz_$$t.py -max_total_time=$(FUZZ_SECONDS) fuzz/work/$$t fuzz/corpus/$$t || exit 1; \
	done

clean:
	rm -rf __pycache__ .pytest_cache .coverage htmlcov coverage.xml
	rm -rf daxus/__pycache__ tests/__pycache__
	rm -rf *.egg-info dist build .mypy_cache fuzz/work fuzz/artifacts
	find . -type f -name "*.pyc" -delete
	find . -type d -name "__pycache__" -delete
