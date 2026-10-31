FROM postgres:17.6-bookworm@sha256:f3bd19c606e442c3d7bdfa8002e03fe260a1023351e0ea4598032022b68dd6e3 AS postgres
# Keep the matching client's shared libraries, including transitive dependencies.
RUN mkdir -p /pg/bin /pg/lib \
    && cp /usr/lib/postgresql/17/bin/pg_dump /usr/lib/postgresql/17/bin/pg_restore /pg/bin/ \
    && ldd /pg/bin/* | awk '/=> \// {print $3}' | sort -u | xargs -I '{}' cp -L '{}' /pg/lib/

FROM restic/restic:0.18.1 AS restic
# Compose supplies the existing locked backend runtime as a build context.
FROM backend_image
USER root
COPY --from=postgres /pg /opt/pg
COPY --from=restic /usr/bin/restic /usr/local/bin/restic
COPY scripts/backup/*.py /opt/backup/
COPY deploy/docker-compose.prod.yml deploy/docker-compose.restore-drill.yml /opt/backup/recovery/
COPY docs/operations/backup-restore.md /opt/backup/recovery/
RUN mkdir /work /status /repository && chown 1000:1000 /work /status /repository
ENV PATH="/opt/pg/bin:$PATH" LD_LIBRARY_PATH="/opt/pg/lib" HOME=/tmp
USER 1000:1000
RUN pg_dump --version && pg_restore --version && restic version \
    && python -c 'import boto3, psycopg'
ENTRYPOINT ["python", "/opt/backup/backup.py"]
CMD ["schedule"]
