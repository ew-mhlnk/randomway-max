FROM python:3.12-slim
WORKDIR /app

# ── Сертификаты Минцифры ──────────────────────────────────────────────
# Нужны для исходящих TLS-запросов к API MAX (platform-api2.max.ru),
# который использует сертификаты российского УЦ.
# Если сборка падает на этом шаге — проверь, что gu-st.ru доступен
# с сервера; при необходимости положи .crt-файлы в backend/certs/ и
# замени curl на COPY.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl \
    && curl -fsSL https://gu-st.ru/content/Other/doc/russian_trusted_root_ca.cer \
         -o /usr/local/share/ca-certificates/russian_trusted_root_ca.crt \
    && curl -fsSL https://gu-st.ru/content/Other/doc/russian_trusted_sub_ca.cer \
         -o /usr/local/share/ca-certificates/russian_trusted_sub_ca.crt \
    && update-ca-certificates \
    && apt-get purge -y curl && apt-get autoremove -y \
    && rm -rf /var/lib/apt/lists/*

# ── Зависимости ───────────────────────────────────────────────────────
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# ── Код ───────────────────────────────────────────────────────────────
COPY . .

EXPOSE 8000
# Применяем миграции и поднимаем API
CMD ["sh", "-c", "alembic upgrade head && uvicorn main:app --host 0.0.0.0 --port 8000"]