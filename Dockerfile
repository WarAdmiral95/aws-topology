FROM python:3.13-slim-bookworm
RUN pip install --no-cache-dir 'boto3>=1.40,<2'
COPY *.py *.html demo.json icons.json graph.js /app/
ENV ATLAS_BIND=0.0.0.0 HOME=/tmp AWS_EC2_METADATA_DISABLED=true
WORKDIR /output
USER 65534:65534
EXPOSE 8080
ENTRYPOINT ["python", "/app/visualize.py"]
CMD ["--serve"]
