.PHONY: dev dev-backend dev-frontend install build check
dev:
	@bash dev.sh
dev-backend:
	@cd backend && . venv/bin/activate && exec uvicorn main:app --reload --host 0.0.0.0 --port 8000
dev-frontend:
	@cd frontend && npx vite --host 0.0.0.0 --port 5173
install:
	@cd backend && python3 -m venv venv && . venv/bin/activate && pip install -r requirements.txt
	@cd frontend && npm install
build:
	@cd frontend && npx vite build
# 和 CI (.github/workflows/ci.yml) 同一套检查, 发 PR 前本地先跑一遍
check:
	@cd backend && . venv/bin/activate && python -m compileall -q . && python smoke_test.py && python -m unittest discover -s tests -t .
	@cd frontend && npm run build
	@cd miniapp && npm run build:mp-weixin
	@echo "all checks passed"
