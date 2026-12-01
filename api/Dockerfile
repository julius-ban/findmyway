FROM golang:1.26 AS build
WORKDIR /src
COPY api/go.mod api/go.sum ./
RUN go mod download
COPY api/ ./
RUN CGO_ENABLED=0 go build -o /out/api .

FROM gcr.io/distroless/static-debian12
COPY --from=build /out/api /api
COPY db/schema.sql /db/schema.sql
ENV SCHEMA_PATH=/db/schema.sql UPLOAD_DIR=/uploads
ENTRYPOINT ["/api"]
