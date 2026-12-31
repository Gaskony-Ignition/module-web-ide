package com.gaskony.scriptide.gateway.routes;

import com.inductiveautomation.ignition.common.model.values.QualityCode;
import com.inductiveautomation.ignition.common.tags.model.TagPath;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import java.util.List;

import static org.assertj.core.api.Assertions.assertThat;

class NewTagsTest {

    @Test
    @DisplayName("a name the platform chose for a top-level tag is said; the ones it was given, and one inside a tag, are not")
    void renamedMeanwhile() {
        List<TagPath> expected = List.of(TagRouteHandler.parse("[default]box/Area 1"), TagRouteHandler.parse("[default]box/Pump"));
        List<QualityCode> codes = List.of(QualityCode.Good, QualityCode.Good.derive("box/AREA 1"),
            QualityCode.Good.derive("box/Pump/a 1"), QualityCode.Good.derive("box/Area 2"));

        List<String> said = NewTags.renamedMeanwhile("default", expected, codes);

        assertThat(said).singleElement().asString().startsWith("'Area 2' is a name that the gateway chose");
    }
}
