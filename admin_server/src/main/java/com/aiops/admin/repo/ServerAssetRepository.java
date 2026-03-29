package com.aiops.admin.repo;

import com.aiops.admin.entity.ServerAsset;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.List;

public interface ServerAssetRepository extends JpaRepository<ServerAsset, Long> {

    List<ServerAsset> findByAuthCode_IdOrderByIdAsc(Long authCodeId);

    boolean existsByIdAndAuthCode_Id(Long id, Long authCodeId);
}
