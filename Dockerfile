# ShieldFont demo site — static, served by nginx. Target: Coolify on a VPS.
#
# This image serves ALREADY-BUILT artefacts. Run `make build` first: the font
# build needs the pinned uv environment and the vendored Liberation Sans, and
# baking that toolchain into a runtime image would be 300 MB to produce two
# files that are in the repo anyway.
FROM nginx:alpine

LABEL org.opencontainers.image.title="ShieldFont demo" \
      org.opencontainers.image.description="A font that lies to scrapers, and the 15 lines that undo it." \
      org.opencontainers.image.licenses="MIT AND OFL-1.1"

RUN rm -f /etc/nginx/conf.d/default.conf
COPY nginx.conf /etc/nginx/conf.d/shieldfont.conf

# site/ carries index.html, assets/*.woff2, and OFL.txt. The licence ships from
# the served root because OFL 1.1 clause 2 requires it to accompany the font.
COPY site/ /usr/share/nginx/html/

EXPOSE 80

HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
    CMD wget -qO- http://127.0.0.1/healthz || exit 1
