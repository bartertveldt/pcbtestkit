# KiCad's own command line behind one HTTP route. The "-full" image includes KiCad's 3D part library; without "-full" the
# download is about 600 MB smaller, and boards are shown without the parts that come from that library.
ARG KICAD_IMAGE=kicad/kicad:10.0-full
FROM ${KICAD_IMAGE}
COPY infra/kicad/server.py /opt/mip/server.py
USER kicad
EXPOSE 8090
HEALTHCHECK --interval=10s --timeout=5s --retries=6 CMD python3 -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8090/health', timeout=4)"
ENTRYPOINT ["python3", "-I", "/opt/mip/server.py"]
