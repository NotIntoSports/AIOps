package com.aiops.admin.config;

import com.aiops.admin.entity.AuthCode;
import com.aiops.admin.repo.AuthCodeRepository;
import lombok.RequiredArgsConstructor;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.stereotype.Component;

/**
 * One-time alignment for existing rows: cumulative counter was added after launch.
 */
@Component
@RequiredArgsConstructor
public class AuthCodeLifetimeBackfill implements ApplicationRunner {

    private final AuthCodeRepository authCodeRepository;

    @Override
    public void run(ApplicationArguments args) {
        for (AuthCode ac : authCodeRepository.findAll()) {
            if (ac.getLifetimeUsedTokens() == 0L && ac.getUsedTokens() > 0L) {
                ac.setLifetimeUsedTokens(ac.getUsedTokens());
                authCodeRepository.save(ac);
            }
        }
    }
}
