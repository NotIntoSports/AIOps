# ---- build ----
FROM maven:3.9-eclipse-temurin-25 AS build
WORKDIR /src

COPY pom.xml .
COPY src ./src
RUN mvn -q -B -DskipTests package

# ---- runtime ----
FROM eclipse-temurin:25-jre-noble
WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends tini curl \
    && rm -rf /var/lib/apt/lists/*

COPY --from=build /src/target/admin-server-*.jar /app/app.jar
COPY runtime-repo /app/data/runtime-repo

EXPOSE 3002

ENV SERVER_PORT=3002 \
    SPRING_DATASOURCE_URL=jdbc:sqlite:file:/app/data/aiops.db?mode=rwc \
    AIOPS_RUNTIME_REPO=/app/data/runtime-repo

ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["sh", "-c", "mkdir -p /app/data/runtime-repo && exec java ${JAVA_OPTS:-} -jar /app/app.jar"]
