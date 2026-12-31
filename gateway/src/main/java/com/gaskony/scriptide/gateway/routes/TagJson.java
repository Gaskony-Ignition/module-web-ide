package com.gaskony.scriptide.gateway.routes;

import com.inductiveautomation.ignition.common.BasicDataset;
import com.inductiveautomation.ignition.common.Dataset;
import com.inductiveautomation.ignition.common.document.DocumentElement;
import com.inductiveautomation.ignition.common.model.values.BasicQualifiedValue;
import com.inductiveautomation.ignition.common.model.values.QualifiedValue;
import com.inductiveautomation.ignition.common.tags.TagUtilities;
import com.inductiveautomation.ignition.common.tags.config.TagConfiguration;
import com.inductiveautomation.ignition.common.tags.config.TagConfigurationModel;
import com.inductiveautomation.ignition.common.tags.config.properties.WellKnownTagProps;

import java.util.ArrayList;
import java.util.List;

/**
 * A tag's configuration as JSON. When a tag with a Document's value becomes a DataSet, by a merge or because the UDT
 * definition of an instance's member did, the platform makes the value a table with the Document in its one cell, and its
 * own writer then never ends: a StackOverflowError for the tag and for every folder it is in. Such a cell is written as
 * its text, so that the tag can be read, exported and saved.
 */
final class TagJson {

    private TagJson() {
    }

    static String of(TagConfigurationModel model) throws Exception {
        withTextCells(model);
        return TagUtilities.jsonToString(TagUtilities.toJsonObject(model));
    }

    static String of(TagConfiguration config) {
        withTextCells(config);
        return TagUtilities.jsonToString(TagUtilities.toJsonObject(config));
    }

    private static void withTextCells(TagConfiguration tag) {
        QualifiedValue value = tag.contains(WellKnownTagProps.Value) ? tag.get(WellKnownTagProps.Value) : null;
        if (value != null && value.getValue() instanceof Dataset table) {
            Dataset texts = withTextCells(table);
            if (texts != table) {
                tag.set(WellKnownTagProps.Value, new BasicQualifiedValue(texts, value.getQuality(), value.getTimestamp()));
            }
        }
        tag.getChildren().forEach(TagJson::withTextCells);
    }

    /** {@code table} itself when no cell of it is a Document. */
    static Dataset withTextCells(Dataset table) {
        List<Class<?>> types = new ArrayList<>(table.getColumnTypes());
        Object[][] cells = new Object[table.getColumnCount()][table.getRowCount()];
        boolean changed = false;
        for (int column = 0; column < cells.length; column++) {
            for (int row = 0; row < cells[column].length; row++) {
                Object cell = table.getValueAt(row, column);
                if (cell instanceof DocumentElement document) {
                    cell = document.toStringNoIndent();
                    types.set(column, String.class);
                    changed = true;
                }
                cells[column][row] = cell;
            }
        }
        return changed ? new BasicDataset(table.getColumnNames(), types, cells) : table;
    }
}
