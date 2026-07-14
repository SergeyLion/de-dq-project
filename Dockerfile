# =====================================================================
# Учебный Docker-образ Postgres с "грязными" данными для задания
# по проверке качества данных (Data Quality)
# =====================================================================
FROM postgres:16

ENV POSTGRES_DB=dataquality
ENV POSTGRES_USER=student
ENV POSTGRES_PASSWORD=student

# Скрипты из этой директории Postgres выполнит автоматически
# при первом старте контейнера (в алфавитном порядке имён файлов)
COPY db/01_ddl.sql /docker-entrypoint-initdb.d/01_ddl.sql
COPY db/02_dirty_data.sql /docker-entrypoint-initdb.d/02_dirty_data.sql

EXPOSE 5432
