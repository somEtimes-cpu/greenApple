FROM postgres:17.12-bookworm@sha256:1eff563f6c868b9b433566e9f3cf6e5c79fbd3b95bf70ec7277d376cdbfc50d7 AS postgres
# Keep the matching client's shared libraries, including transitive dependencies.
RUN mkdir -p /pg/bin /pg/lib \
    && cp /usr/lib/postgresql/17/bin/pg_dump /usr/lib/postgresql/17/bin/pg_restore /pg/bin/ \
    && ldd /pg/bin/* | awk '/=> \// {print $3}' | sort -u | xargs -I '{}' cp -L '{}' /pg/lib/

FROM restic/restic:0.18.1@sha256:39d9072fb5651c80d75c7a811612eb60b4c06b32ffe87c2e9f3c7222e1797e76 AS restic
# Compose supplies the existing locked backend runtime as a build context.
FROM backend_image
USER root
COPY --from=postgres /pg /opt/pg
COPY --from=restic /usr/bin/restic /usr/local/bin/restic
COPY scripts/backup/*.py /opt/backup/
COPY deploy/docker-compose.prod.yml deploy/docker-compose.restore-drill.yml /opt/backup/recovery/
COPY docs/OPERATIONS.md /opt/backup/recovery/
RUN mkdir /work /status /repository && chown 1000:1000 /work /status /repository
ENV PATH="/opt/pg/bin:$PATH" LD_LIBRARY_PATH="/opt/pg/lib" HOME=/tmp
USER 1000:1000
RUN pg_dump --version && pg_restore --version && restic version \
    && python -c 'import boto3, psycopg'
ENTRYPOINT ["python", "/opt/backup/backup.py"]
CMD ["schedule"]
