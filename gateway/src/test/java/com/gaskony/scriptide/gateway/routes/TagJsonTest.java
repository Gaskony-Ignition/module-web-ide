package com.gaskony.scriptide.gateway.routes;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertSame;

import com.inductiveautomation.ignition.common.BasicDataset;
import com.inductiveautomation.ignition.common.Dataset;
import com.inductiveautomation.ignition.common.document.DocumentElement;
import com.inductiveautomation.ignition.common.gson.JsonParser;

import java.util.List;

import org.junit.jupiter.api.Test;

class TagJsonTest {

    @Test
    void onlyADocumentInACellIsMadeText() {
        DocumentElement document = DocumentElement.fromJson(new JsonParser().parse("{\"a\":[1,null]}"));
        Dataset table = new BasicDataset(List.of("n", "value"), List.of(Integer.class, DocumentElement.class),
            new Object[][] {{1, 2, 3}, {document, null, document}});

        Dataset texts = TagJson.withTextCells(table);

        assertEquals(List.of(Integer.class, String.class), texts.getColumnTypes());
        assertEquals(List.of("n", "value"), texts.getColumnNames());
        assertEquals(3, texts.getRowCount());
        assertEquals(2, texts.getValueAt(1, 0));
        assertEquals("{\"a\":[1,null]}", String.valueOf(texts.getValueAt(0, 1)).replaceAll("\\s", ""));
        assertEquals(null, texts.getValueAt(1, 1));
        assertSame(texts, TagJson.withTextCells(texts));
    }
}
