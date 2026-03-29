package com.aiops.admin.repo;

import com.aiops.admin.entity.AiProvider;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.List;

public interface AiProviderRepository extends JpaRepository<AiProvider, Long> {

    List<AiProvider> findByActiveTrueOrderBySortOrderAscIdAsc();
}
