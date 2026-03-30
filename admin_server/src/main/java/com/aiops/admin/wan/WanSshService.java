package com.aiops.admin.wan;

import lombok.extern.slf4j.Slf4j;
import net.schmizz.sshj.SSHClient;
import net.schmizz.sshj.connection.channel.direct.Session;
import net.schmizz.sshj.transport.verification.PromiscuousVerifier;
import org.springframework.stereotype.Service;

import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.concurrent.TimeUnit;

@Slf4j
@Service
public class WanSshService {

    public WanSshResult execute(String host, int port, String username, char[] password, String command, Duration timeout) throws Exception {
        PublicInetAddresses.requireWanHost(host);
        String cmd = command != null ? command.trim() : "";
        if (cmd.isEmpty()) {
            WanSecretUtil.wipe(password);
            return new WanSshResult(false, -1, "", "empty_command");
        }
        String pwdTransient = new String(password);
        WanSecretUtil.wipe(password);

        SSHClient ssh = new SSHClient();
        ssh.addHostKeyVerifier(new PromiscuousVerifier());
        long seconds = Math.max(5, timeout != null ? timeout.getSeconds() : 60);
        try {
            ssh.setConnectTimeout((int) TimeUnit.SECONDS.toMillis(Math.min(seconds, 120)));
            ssh.connect(host, port);
            ssh.authPassword(username, pwdTransient);
            try (Session session = ssh.startSession()) {
                Session.Command exec = session.exec(cmd);
                exec.join(seconds, TimeUnit.SECONDS);
                Integer st = exec.getExitStatus();
                int exit = st != null ? st : -1;
                byte[] ob = exec.getInputStream().readAllBytes();
                byte[] eb = exec.getErrorStream().readAllBytes();
                String out = new String(ob, StandardCharsets.UTF_8).trim();
                String err = new String(eb, StandardCharsets.UTF_8).trim();
                return new WanSshResult(true, exit, out, err);
            }
        } finally {
            try {
                ssh.disconnect();
            } catch (Exception e) {
                log.debug("ssh disconnect: {}", e.getMessage());
            }
        }
    }
}
