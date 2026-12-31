package com.gaskony.scriptide.gateway.routes;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import static org.assertj.core.api.Assertions.assertThat;

/** What the gateway makes of the names is the live suite's to check. */
class KeepBothTest {

    @Test
    @DisplayName("the next name counts up a number at the end, and starts one where there is none")
    void next() {
        assertThat(KeepBoth.next("Area")).isEqualTo("Area 1");
        assertThat(KeepBoth.next("Area 1")).isEqualTo("Area 2");
        assertThat(KeepBoth.next("Pump9")).isEqualTo("Pump10");
        assertThat(KeepBoth.next("A2b")).isEqualTo("A2b 1");
        assertThat(KeepBoth.next("C07")).isEqualTo("C08");
        assertThat(KeepBoth.next("C99")).isEqualTo("C100");
        // Longer than a counter: only its last digits count.
        assertThat(KeepBoth.next("20261231235959")).isEqualTo("20261231235960");
    }
}
