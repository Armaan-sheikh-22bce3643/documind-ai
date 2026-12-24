FROM node:24.13.1-bookworm-slim@sha256:a81a03dd965b4052269a57fac857004022b522a4bf06e7a739e25e18bce45af2 AS build
WORKDIR /src
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY index.html vite.config.js ./
COPY public/ ./public/
COPY src/ ./src/
ARG VITE_MAX_PDF_UPLOAD_BYTES=10485760
ENV VITE_API_BASE_URL=/api VITE_MAX_PDF_UPLOAD_BYTES=$VITE_MAX_PDF_UPLOAD_BYTES
RUN npm run build

FROM nginx:1.30.1-alpine@sha256:c819f83c54b0361f5557601bf5eb4943d09360e7a7fdf426afc466570f45874d
COPY nginx.conf /etc/nginx/nginx.conf
COPY --from=build /src/dist/ /usr/share/nginx/html/
USER 101:101
EXPOSE 8080
HEALTHCHECK --interval=5s --timeout=3s --start-period=5s --retries=8 \
  CMD ["wget", "-q", "-T", "2", "--header", "Host: 127.0.0.1:8001", "-O", "/dev/null", "http://127.0.0.1:8080/api/health"]
ENTRYPOINT ["nginx", "-g", "daemon off;"]
