package com.aiops.admin.repo;

import com.aiops.admin.entity.AdminErrorLog;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

public interface AdminErrorLogRepository extends JpaRepository<AdminErrorLog, Long> {

    @Query(
            "SELECT e FROM AdminErrorLog e WHERE "
                    + "(:license = '' OR LOWER(e.licenseId) LIKE LOWER(CONCAT('%', :license, '%'))) AND "
                    + "(:level = '' OR e.level = :level) "
                    + "ORDER BY e.id DESC"
    )
    Page<AdminErrorLog> search(
            @Param("license") String license,
            @Param("level") String level,
            Pageable pageable
    );
}
