# The build script places a verified/exported rootfs.tar beside this Dockerfile.
# Final image is scratch-based so build-stage packages are not inherited as layers.
FROM scratch
ADD rootfs.tar /
ENV PATH="/usr/local/bin:/usr/local/sbin:/usr/bin:/usr/sbin:/bin:/sbin" \
    HOME="/tmp" \
    PYTHONDONTWRITEBYTECODE="1" \
    PYTHONNOUSERSITE="1"
LABEL org.opencontainers.image.title="Solaceo secure runner candidate" \
      org.opencontainers.image.description="Flattened local runtime. Origin and build materials are recorded in the security review; not production approved."
CMD ["python3"]
