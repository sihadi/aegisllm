# Entrée unique en HTTPS (section 6.2) : Nginx sans privilèges (utilisateur nginx, uid 101),
# ports internes 8080 (redirection) et 8443 (HTTPS), publiés en 80 et 443.
FROM nginxinc/nginx-unprivileged:1.29-alpine
USER root
# Quelques essais : le DNS de Docker Desktop est parfois indisponible quelques secondes.
RUN for i in 1 2 3 4 5; do apk add --no-cache openssl && break; sleep 10; done \
 && command -v openssl \
 && mkdir -p /etc/nginx/certs && chown 101:101 /etc/nginx/certs
COPY docker/nginx/default.conf /etc/nginx/conf.d/default.conf
COPY --chmod=0555 docker/nginx/10-self-signed-cert.sh /docker-entrypoint.d/10-self-signed-cert.sh
USER 101
EXPOSE 8080 8443
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=5 \
  CMD ["wget", "-q", "--spider", "--no-check-certificate", "https://localhost:8443/nginx-health"]
