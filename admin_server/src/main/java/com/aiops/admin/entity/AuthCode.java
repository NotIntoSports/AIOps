package com.aiops.admin.entity;

import jakarta.persistence.*;
import lombok.*;

import java.time.Instant;

@Entity
@Table(name = "auth_codes")
@Getter
@Setter
@NoArgsConstructor
@AllArgsConstructor
@Builder
public class AuthCode {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    /** Business license id (UUID string) embedded in Base64 auth payload. */
    @Column(nullable = false, unique = true, length = 64)
    private String code;

    @Column(length = 32)
    private String bindMac;

    @Column(nullable = false)
    @Builder.Default
    private long usedTokens = 0L;

    /**
     * Total tokens ever consumed across resets; never cleared by admin "reset usage".
     */
    @Column(nullable = false)
    @Builder.Default
    private long lifetimeUsedTokens = 0L;

    @Column(nullable = false)
    private long totalQuota;

    @Column(nullable = false)
    private Instant expiryDate;

    @Column(nullable = false, length = 32)
    @Builder.Default
    private String status = "ACTIVE";

    @Column(length = 256)
    private String lastComputerName;

    @Column(length = 64)
    private String lastIp;

    @Column(length = 128)
    private String lastAiProvider;

    @Column(length = 128)
    private String lastAiModel;

    private Instant lastAiUsedAt;

    /**
     * When set, chat/vision for this license uses only this AI provider row (must be active),
     * instead of global failover order. Null = use default global ordering.
     */
    @Column(name = "pinned_ai_provider_id")
    private Long pinnedAiProviderId;

    private Instant lastHeartbeat;

    @Column(nullable = false)
    private Instant createdAt;

    @PrePersist
    void prePersist() {
        if (createdAt == null) {
            createdAt = Instant.now();
        }
    }
}
