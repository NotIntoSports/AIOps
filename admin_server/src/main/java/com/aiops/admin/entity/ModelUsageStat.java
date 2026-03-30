package com.aiops.admin.entity;

import jakarta.persistence.*;
import lombok.*;

import java.time.Instant;

@Entity
@Table(
        name = "model_usage_stats",
        uniqueConstraints = {
                @UniqueConstraint(name = "uk_model_usage_provider_model", columnNames = {"providerName", "modelName"})
        }
)
@Getter
@Setter
@NoArgsConstructor
@AllArgsConstructor
@Builder
public class ModelUsageStat {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(nullable = false, length = 128)
    private String providerName;

    @Column(nullable = false, length = 128)
    private String modelName;

    @Column(nullable = false)
    @Builder.Default
    private long totalTokens = 0L;

    @Column(nullable = false)
    @Builder.Default
    private long requestCount = 0L;

    private Instant lastUsedAt;
}

