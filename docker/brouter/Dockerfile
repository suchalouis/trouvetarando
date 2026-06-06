FROM eclipse-temurin:17-jre

ARG BROUTER_VERSION=1.7.9

RUN apt-get update && \
    apt-get install -y --no-install-recommends curl unzip wget && \
    mkdir -p /opt/brouter && \
    cd /opt/brouter && \
    curl -fsSL "https://github.com/abrensch/brouter/releases/download/v${BROUTER_VERSION}/brouter-${BROUTER_VERSION}.zip" -o brouter.zip && \
    unzip -q brouter.zip && \
    mv "brouter-${BROUTER_VERSION}"/* . && \
    rmdir "brouter-${BROUTER_VERSION}" && \
    ln -s "brouter-${BROUTER_VERSION}-all.jar" brouter.jar && \
    mkdir -p customprofiles && \
    rm brouter.zip && \
    apt-get purge -y curl unzip && \
    apt-get autoremove -y && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /opt/brouter

EXPOSE 17777

# btools.server.RouteServer args : segments_dir profiles_dir custom_profiles_dir port max_running_requests
CMD ["sh", "-c", "java -Xmx${JAVA_XMX:-1g} -cp brouter.jar btools.server.RouteServer /segments4 profiles2 customprofiles ${PORT:-17777} 1"]
