FROM python:3.12-slim
WORKDIR /app
COPY contract_review ./contract_review
COPY static ./static
ENV HOST=0.0.0.0 PORT=8765 CONTRACT_DB=/app/data/contracts.db
RUN mkdir -p /app/data
EXPOSE 8765
CMD ["python3", "-m", "contract_review"]
