package com.aiops.admin.repo;

import com.aiops.admin.entity.ModelUsageStat;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.Optional;

public interface ModelUsageStatRepository extends JpaRepository<ModelUsageStat, Long> {

    Optional<ModelUsageStat> findByProviderNameAndModelName(String providerName, String modelName);

    Page<ModelUsageStat> findByTotalTokensGreaterThan(long minTokens, Pageable pageable);
}

