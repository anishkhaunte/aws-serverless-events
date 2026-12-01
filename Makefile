.PHONY: setup test deploy smoke poison destroy

setup:
	uv sync

test:
	uv run pytest -q

deploy:
	terraform -chdir=infra init
	terraform -chdir=infra apply

smoke:
	./scripts/smoke_test.sh

poison:
	./scripts/send_poison_message.sh

destroy:
	terraform -chdir=infra destroy
