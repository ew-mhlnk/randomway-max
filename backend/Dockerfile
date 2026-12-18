# backend\Dockerfile

FROM python:3.12-slim
WORKDIR /app

# Сертификаты Минцифры: API MAX (platform-api2.max.ru) подписан российским УЦ.
# Если сборка падает на этом шаге — gu-st.ru недоступен с сервера; тогда положите
# .crt-файлы в backend/certs/ и замените curl на COPY.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl openssl \
    && cd /usr/local/share/ca-certificates \
    && for n in root sub; do \
         curl -fsSL "https://gu-st.ru/content/Other/doc/russian_trusted_${n}_ca.cer" -o "ru_${n}.cer" \
         && (grep -q "BEGIN CERTIFICATE" "ru_${n}.cer" && mv "ru_${n}.cer" "russian_trusted_${n}_ca.crt" \
             || (openssl x509 -inform DER -in "ru_${n}.cer" -out "russian_trusted_${n}_ca.crt" && rm "ru_${n}.cer")) || exit 1; \
       done \
    && update-ca-certificates \
    && apt-get purge -y curl && apt-get autoremove -y \
    && rm -rf /var/lib/apt/lists/*
# Для библиотек, которые берут сертификаты не из системы
ENV SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt


# Копируем зависимости и устанавливаем
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Копируем весь код
COPY . .

# ГОВОРИМ COOLIFY, КАКОЙ ПОРТ ОТКРЫТ (Именно этого не хватало!)
EXPOSE 8000

CMD ["sh", "-c", "alembic upgrade head && uvicorn main:app --host 0.0.0.0 --port 8000"]