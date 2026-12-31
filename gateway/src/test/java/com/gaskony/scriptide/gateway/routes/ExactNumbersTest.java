package com.gaskony.scriptide.gateway.routes;

import com.google.gson.JsonObject;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import java.util.List;

import static org.assertj.core.api.Assertions.assertThat;

class ExactNumbersTest {

    private static JsonObject json(String text) {
        return TagRouteHandler.parseObject(text);
    }

    @Test
    @DisplayName("a whole number beyond 2^53 with no data type named goes as text, at any depth and in a list")
    void asText() {
        assertThat(ExactNumbers.asText(json("{\"tags\":[{\"name\":\"i\",\"tags\":[{\"name\":\"m\",\"value\":9007199254740993},"
            + "{\"name\":\"n\",\"value\":[1,-9007199254740993]}]}]}")))
            .hasToString("{\"tags\":[{\"name\":\"i\",\"tags\":[{\"name\":\"m\",\"value\":\"9007199254740993\"},"
                + "{\"name\":\"n\",\"value\":[1,\"-9007199254740993\"]}]}]}");
        assertThat(ExactNumbers.asText(json("{\"value\":9007199254740993,\"dataType\":{\"bindType\":\"parameter\"}}"))
            .get("value").getAsJsonPrimitive().isString()).isTrue();
    }

    @Test
    @DisplayName("anything else is sent as it is")
    void leftAlone() {
        for (String same : List.of("{\"value\":9007199254740992}", "{\"value\":4.7}", "{\"value\":\"9007199254740993\"}",
            "{\"value\":9007199254740993,\"dataType\":\"Int8\"}", "{\"value\":1e300}", "{\"value\":9223372036854775808}",
            "{\"value\":{\"a\":9007199254740993}}",
            "{\"value\":[[9007199254740993],1]}", "{\"value\":null,\"tags\":[]}")) {
            JsonObject document = json(same);
            assertThat(ExactNumbers.asText(document)).as(same).isSameAs(document).hasToString(same);
        }
    }
}
