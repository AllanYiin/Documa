-- Captured from Documa Stage 5 with real schema v1 and two parsed Python files.
PRAGMA user_version = 1;
BEGIN TRANSACTION;
CREATE TABLE blindspots (
            blindspot_id TEXT PRIMARY KEY,
            file_id TEXT NOT NULL,
            code TEXT NOT NULL,
            source_locator TEXT NOT NULL,
            start_line INTEGER,
            end_line INTEGER,
            start_column INTEGER,
            end_column INTEGER,
            expression TEXT NOT NULL DEFAULT '',
            metadata_json TEXT NOT NULL DEFAULT '{}',
            FOREIGN KEY(file_id) REFERENCES files(file_id) ON DELETE CASCADE
        );
CREATE TABLE changes (
            generation TEXT NOT NULL,
            change_type TEXT NOT NULL,
            entity_type TEXT NOT NULL,
            entity_id TEXT NOT NULL,
            before_json TEXT,
            after_json TEXT,
            PRIMARY KEY(generation, entity_type, entity_id, change_type)
        );
INSERT INTO "changes" VALUES('90cb6d21e4d100ee8650167a','added','node','cf_1b981bcd36e7ee36c45c848a',NULL,'{"kind":"file","qualifiedName":"alpha.py","contentHash":"sha256:4e6a84c520c734a2c909a63985d153645eb29fbc1999d15ee40d3ab0ed8f797e"}');
INSERT INTO "changes" VALUES('90cb6d21e4d100ee8650167a','added','node','cf_ba30becbbbeda137e1a584ce',NULL,'{"kind":"file","qualifiedName":"beta.py","contentHash":"sha256:05afea62ecf49c65d9049d2e6a63e3bcdf4708f4bfe779bfcaa1da842cceafbd"}');
INSERT INTO "changes" VALUES('90cb6d21e4d100ee8650167a','added','node','cm_b63fdc38065d0eae38344d84',NULL,'{"kind":"module","qualifiedName":"alpha","contentHash":"sha256:4e6a84c520c734a2c909a63985d153645eb29fbc1999d15ee40d3ab0ed8f797e"}');
INSERT INTO "changes" VALUES('90cb6d21e4d100ee8650167a','added','node','cm_d7aaef63ba7f624ec4ce14ab',NULL,'{"kind":"module","qualifiedName":"beta","contentHash":"sha256:05afea62ecf49c65d9049d2e6a63e3bcdf4708f4bfe779bfcaa1da842cceafbd"}');
INSERT INTO "changes" VALUES('90cb6d21e4d100ee8650167a','added','node','cs_203023b1b5285d68ed18abd2',NULL,'{"kind":"function","qualifiedName":"alpha.caller","contentHash":"sha256:2823bde5414b1d0f7484e037d0d85049afbdcf5cf5e88e903e384465f04624f4"}');
INSERT INTO "changes" VALUES('90cb6d21e4d100ee8650167a','added','node','cs_eec6a2b9c5385bd874667a60',NULL,'{"kind":"function","qualifiedName":"beta.baseline","contentHash":"sha256:c6cb81f5aab45963ea0ad977ab4e3bfcf1752111138e0946e432d57c50b1dc35"}');
INSERT INTO "changes" VALUES('90cb6d21e4d100ee8650167a','added','node','cws_6ff9d00b9f7896ea2c5ca4b5',NULL,'{"kind":"workspace","qualifiedName":"__WORKSPACE_ID__","contentHash":"sha256:97c39ac31b06e8da88ebf5e5e78900951955fdbb468ca61c3ad9ef6a68b183b7"}');
INSERT INTO "changes" VALUES('90cb6d21e4d100ee8650167a','added','edge','ce_349ab2fbd7ff2c3e93c5fa45',NULL,'{"sourceNodeId":"cf_1b981bcd36e7ee36c45c848a","targetNodeId":"cm_b63fdc38065d0eae38344d84","type":"defines","resolution":"EXACT"}');
INSERT INTO "changes" VALUES('90cb6d21e4d100ee8650167a','added','edge','ce_388f55d6f62467d5793a716a',NULL,'{"sourceNodeId":"cm_d7aaef63ba7f624ec4ce14ab","targetNodeId":"cs_eec6a2b9c5385bd874667a60","type":"defines","resolution":"EXACT"}');
INSERT INTO "changes" VALUES('90cb6d21e4d100ee8650167a','added','edge','ce_533bf4980ce1d68b1352e10e',NULL,'{"sourceNodeId":"cm_b63fdc38065d0eae38344d84","targetNodeId":"cs_203023b1b5285d68ed18abd2","type":"contains","resolution":"EXACT"}');
INSERT INTO "changes" VALUES('90cb6d21e4d100ee8650167a','added','edge','ce_5fd98235b779af67510591f3',NULL,'{"sourceNodeId":"cm_b63fdc38065d0eae38344d84","targetNodeId":"cs_203023b1b5285d68ed18abd2","type":"exports","resolution":"EXACT"}');
INSERT INTO "changes" VALUES('90cb6d21e4d100ee8650167a','added','edge','ce_69642bdfe3cfb27848cc6e4f',NULL,'{"sourceNodeId":"cm_d7aaef63ba7f624ec4ce14ab","targetNodeId":"cs_eec6a2b9c5385bd874667a60","type":"exports","resolution":"EXACT"}');
INSERT INTO "changes" VALUES('90cb6d21e4d100ee8650167a','added','edge','ce_6bd6078e792713c4101cf2ce',NULL,'{"sourceNodeId":"cm_b63fdc38065d0eae38344d84","targetNodeId":"cs_203023b1b5285d68ed18abd2","type":"defines","resolution":"EXACT"}');
INSERT INTO "changes" VALUES('90cb6d21e4d100ee8650167a','added','edge','ce_6fd172cddb21ef0fb3fa6d19',NULL,'{"sourceNodeId":"cm_b63fdc38065d0eae38344d84","targetNodeId":"cs_eec6a2b9c5385bd874667a60","type":"imports_symbol","resolution":"RESOLVED"}');
INSERT INTO "changes" VALUES('90cb6d21e4d100ee8650167a','added','edge','ce_70a09f37677e64e5bb1a6ae8',NULL,'{"sourceNodeId":"cf_ba30becbbbeda137e1a584ce","targetNodeId":"cm_d7aaef63ba7f624ec4ce14ab","type":"defines","resolution":"EXACT"}');
INSERT INTO "changes" VALUES('90cb6d21e4d100ee8650167a','added','edge','ce_8921354dd75d2a7302c5ac53',NULL,'{"sourceNodeId":"cm_b63fdc38065d0eae38344d84","targetNodeId":"cm_d7aaef63ba7f624ec4ce14ab","type":"imports_module","resolution":"RESOLVED"}');
INSERT INTO "changes" VALUES('90cb6d21e4d100ee8650167a','added','edge','ce_c2f8950f80310715ac7f1840',NULL,'{"sourceNodeId":"cws_6ff9d00b9f7896ea2c5ca4b5","targetNodeId":"cf_1b981bcd36e7ee36c45c848a","type":"contains","resolution":"EXACT"}');
INSERT INTO "changes" VALUES('90cb6d21e4d100ee8650167a','added','edge','ce_e5549d9d513c852ae01d0cb4',NULL,'{"sourceNodeId":"cs_203023b1b5285d68ed18abd2","targetNodeId":"cs_eec6a2b9c5385bd874667a60","type":"calls","resolution":"RESOLVED"}');
INSERT INTO "changes" VALUES('90cb6d21e4d100ee8650167a','added','edge','ce_e93267e2cc458ab6db6df9cb',NULL,'{"sourceNodeId":"cm_d7aaef63ba7f624ec4ce14ab","targetNodeId":"cs_eec6a2b9c5385bd874667a60","type":"contains","resolution":"EXACT"}');
INSERT INTO "changes" VALUES('90cb6d21e4d100ee8650167a','added','edge','ce_ec301916844e4b6efc8832b1',NULL,'{"sourceNodeId":"cws_6ff9d00b9f7896ea2c5ca4b5","targetNodeId":"cf_ba30becbbbeda137e1a584ce","type":"contains","resolution":"EXACT"}');
CREATE TABLE edges (
            edge_id TEXT PRIMARY KEY,
            source_node_id TEXT NOT NULL,
            target_node_id TEXT NOT NULL,
            type TEXT NOT NULL,
            resolution TEXT NOT NULL,
            resolver TEXT NOT NULL,
            occurrence_id TEXT,
            file_id TEXT,
            start_line INTEGER,
            end_line INTEGER,
            start_column INTEGER,
            end_column INTEGER,
            evidence_hash TEXT,
            confidence REAL,
            metadata_json TEXT NOT NULL DEFAULT '{}'
        );
INSERT INTO "edges" VALUES('ce_349ab2fbd7ff2c3e93c5fa45','cf_1b981bcd36e7ee36c45c848a','cm_b63fdc38065d0eae38344d84','defines','EXACT','python-ast-v1',NULL,'cf_1b981bcd36e7ee36c45c848a',1,4,0,0,'sha256:4e6a84c520c734a2c909a63985d153645eb29fbc1999d15ee40d3ab0ed8f797e',NULL,'{}');
INSERT INTO "edges" VALUES('ce_533bf4980ce1d68b1352e10e','cm_b63fdc38065d0eae38344d84','cs_203023b1b5285d68ed18abd2','contains','EXACT','python-ast-v1',NULL,'cf_1b981bcd36e7ee36c45c848a',3,4,0,21,'sha256:4e6a84c520c734a2c909a63985d153645eb29fbc1999d15ee40d3ab0ed8f797e',NULL,'{}');
INSERT INTO "edges" VALUES('ce_6bd6078e792713c4101cf2ce','cm_b63fdc38065d0eae38344d84','cs_203023b1b5285d68ed18abd2','defines','EXACT','python-ast-v1',NULL,'cf_1b981bcd36e7ee36c45c848a',3,4,0,21,'sha256:4e6a84c520c734a2c909a63985d153645eb29fbc1999d15ee40d3ab0ed8f797e',NULL,'{}');
INSERT INTO "edges" VALUES('ce_5fd98235b779af67510591f3','cm_b63fdc38065d0eae38344d84','cs_203023b1b5285d68ed18abd2','exports','EXACT','python-ast-v1',NULL,'cf_1b981bcd36e7ee36c45c848a',3,4,0,21,'sha256:4e6a84c520c734a2c909a63985d153645eb29fbc1999d15ee40d3ab0ed8f797e',NULL,'{}');
INSERT INTO "edges" VALUES('ce_70a09f37677e64e5bb1a6ae8','cf_ba30becbbbeda137e1a584ce','cm_d7aaef63ba7f624ec4ce14ab','defines','EXACT','python-ast-v1',NULL,'cf_ba30becbbbeda137e1a584ce',1,2,0,0,'sha256:05afea62ecf49c65d9049d2e6a63e3bcdf4708f4bfe779bfcaa1da842cceafbd',NULL,'{}');
INSERT INTO "edges" VALUES('ce_e93267e2cc458ab6db6df9cb','cm_d7aaef63ba7f624ec4ce14ab','cs_eec6a2b9c5385bd874667a60','contains','EXACT','python-ast-v1',NULL,'cf_ba30becbbbeda137e1a584ce',1,2,0,22,'sha256:05afea62ecf49c65d9049d2e6a63e3bcdf4708f4bfe779bfcaa1da842cceafbd',NULL,'{}');
INSERT INTO "edges" VALUES('ce_388f55d6f62467d5793a716a','cm_d7aaef63ba7f624ec4ce14ab','cs_eec6a2b9c5385bd874667a60','defines','EXACT','python-ast-v1',NULL,'cf_ba30becbbbeda137e1a584ce',1,2,0,22,'sha256:05afea62ecf49c65d9049d2e6a63e3bcdf4708f4bfe779bfcaa1da842cceafbd',NULL,'{}');
INSERT INTO "edges" VALUES('ce_69642bdfe3cfb27848cc6e4f','cm_d7aaef63ba7f624ec4ce14ab','cs_eec6a2b9c5385bd874667a60','exports','EXACT','python-ast-v1',NULL,'cf_ba30becbbbeda137e1a584ce',1,2,0,22,'sha256:05afea62ecf49c65d9049d2e6a63e3bcdf4708f4bfe779bfcaa1da842cceafbd',NULL,'{}');
INSERT INTO "edges" VALUES('ce_c2f8950f80310715ac7f1840','cws_6ff9d00b9f7896ea2c5ca4b5','cf_1b981bcd36e7ee36c45c848a','contains','EXACT','python-ast-v1',NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,'{}');
INSERT INTO "edges" VALUES('ce_ec301916844e4b6efc8832b1','cws_6ff9d00b9f7896ea2c5ca4b5','cf_ba30becbbbeda137e1a584ce','contains','EXACT','python-ast-v1',NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,'{}');
INSERT INTO "edges" VALUES('ce_8921354dd75d2a7302c5ac53','cm_b63fdc38065d0eae38344d84','cm_d7aaef63ba7f624ec4ce14ab','imports_module','RESOLVED','python-ast-v1','co_426ad177a50583b0796f98a0','cf_1b981bcd36e7ee36c45c848a',1,1,0,25,'sha256:4e6a84c520c734a2c909a63985d153645eb29fbc1999d15ee40d3ab0ed8f797e',1.0,'{"classification":"runtime","importedModule":"beta","importedName":"baseline"}');
INSERT INTO "edges" VALUES('ce_6fd172cddb21ef0fb3fa6d19','cm_b63fdc38065d0eae38344d84','cs_eec6a2b9c5385bd874667a60','imports_symbol','RESOLVED','python-ast-v1','co_426ad177a50583b0796f98a0','cf_1b981bcd36e7ee36c45c848a',1,1,0,25,'sha256:4e6a84c520c734a2c909a63985d153645eb29fbc1999d15ee40d3ab0ed8f797e',1.0,'{"classification":"runtime","importedModule":"beta","importedName":"baseline"}');
INSERT INTO "edges" VALUES('ce_e5549d9d513c852ae01d0cb4','cs_203023b1b5285d68ed18abd2','cs_eec6a2b9c5385bd874667a60','calls','RESOLVED','python-ast-v1','co_5d7879cb9e6161967be22580','cf_1b981bcd36e7ee36c45c848a',4,4,11,21,'sha256:4e6a84c520c734a2c909a63985d153645eb29fbc1999d15ee40d3ab0ed8f797e',1.0,'{"expression":"baseline"}');
CREATE TABLE enrichments (
            node_id TEXT NOT NULL,
            provider TEXT NOT NULL,
            provider_version TEXT NOT NULL,
            source_hash TEXT NOT NULL,
            summary TEXT NOT NULL,
            PRIMARY KEY(node_id, provider, provider_version, source_hash)
        );
CREATE TABLE files (
            file_id TEXT PRIMARY KEY,
            relative_path TEXT NOT NULL UNIQUE,
            source_root TEXT NOT NULL,
            language TEXT NOT NULL,
            digest TEXT NOT NULL,
            parse_status TEXT NOT NULL,
            error_code TEXT,
            error_message TEXT
        );
INSERT INTO "files" VALUES('cf_1b981bcd36e7ee36c45c848a','alpha.py','__WORKSPACE_ROOT__','python','sha256:4e6a84c520c734a2c909a63985d153645eb29fbc1999d15ee40d3ab0ed8f797e','ok',NULL,NULL);
INSERT INTO "files" VALUES('cf_ba30becbbbeda137e1a584ce','beta.py','__WORKSPACE_ROOT__','python','sha256:05afea62ecf49c65d9049d2e6a63e3bcdf4708f4bfe779bfcaa1da842cceafbd','ok',NULL,NULL);
CREATE TABLE metadata (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
INSERT INTO "metadata" VALUES('active_generation','90cb6d21e4d100ee8650167a');
INSERT INTO "metadata" VALUES('analysis_profile','hybrid');
INSERT INTO "metadata" VALUES('analyzer_version','python-ast-v1');
INSERT INTO "metadata" VALUES('previous_generation','');
INSERT INTO "metadata" VALUES('receipt_index_digest','sha256:f7eaa6c8de4830fbebd58b19ef94509bb426d37d6f3a3bb12410b5b7ae3d2c69');
INSERT INTO "metadata" VALUES('schema_version','1');
INSERT INTO "metadata" VALUES('scope','{"adapters":{"python-ast":"python-ast-v1","repository-document":"document-ir-v1"},"analysis_profile":"hybrid","document_paths":[],"exclude":[],"include":[],"languages":["python"],"source_roots":["."]}');
INSERT INTO "metadata" VALUES('source_tree_hash','sha256:97c39ac31b06e8da88ebf5e5e78900951955fdbb468ca61c3ad9ef6a68b183b7');
INSERT INTO "metadata" VALUES('workspace_id','__WORKSPACE_ID__');
INSERT INTO "metadata" VALUES('workspace_root','__WORKSPACE_ROOT__');
CREATE TABLE metrics (
            node_id TEXT PRIMARY KEY,
            fan_in INTEGER NOT NULL DEFAULT 0,
            fan_out INTEGER NOT NULL DEFAULT 0,
            afferent_coupling INTEGER NOT NULL DEFAULT 0,
            efferent_coupling INTEGER NOT NULL DEFAULT 0,
            instability REAL NOT NULL DEFAULT 0,
            cycle_id TEXT,
            cycle_size INTEGER NOT NULL DEFAULT 0
        );
INSERT INTO "metrics" VALUES('cws_6ff9d00b9f7896ea2c5ca4b5',0,2,0,2,1.0,NULL,0);
INSERT INTO "metrics" VALUES('cf_1b981bcd36e7ee36c45c848a',1,1,1,1,0.5,NULL,0);
INSERT INTO "metrics" VALUES('cm_b63fdc38065d0eae38344d84',1,3,0,1,1.0,NULL,0);
INSERT INTO "metrics" VALUES('cs_203023b1b5285d68ed18abd2',1,1,1,1,0.5,NULL,0);
INSERT INTO "metrics" VALUES('cf_ba30becbbbeda137e1a584ce',1,1,1,1,0.5,NULL,0);
INSERT INTO "metrics" VALUES('cm_d7aaef63ba7f624ec4ce14ab',2,1,1,0,0.0,NULL,0);
INSERT INTO "metrics" VALUES('cs_eec6a2b9c5385bd874667a60',3,0,3,0,0.0,NULL,0);
CREATE TABLE nodes (
            node_id TEXT PRIMARY KEY,
            file_id TEXT,
            kind TEXT NOT NULL,
            qualified_name TEXT NOT NULL,
            display_name TEXT NOT NULL,
            source_locator TEXT,
            content_hash TEXT,
            start_line INTEGER,
            end_line INTEGER,
            start_column INTEGER,
            end_column INTEGER,
            parent_id TEXT,
            signature TEXT,
            docstring TEXT,
            summary TEXT,
            role TEXT,
            metadata_json TEXT NOT NULL DEFAULT '{}',
            FOREIGN KEY(file_id) REFERENCES files(file_id) ON DELETE CASCADE
        );
INSERT INTO "nodes" VALUES('cws_6ff9d00b9f7896ea2c5ca4b5',NULL,'workspace','__WORKSPACE_ID__','schema-v1-repo','.','sha256:97c39ac31b06e8da88ebf5e5e78900951955fdbb468ca61c3ad9ef6a68b183b7',NULL,NULL,NULL,NULL,NULL,NULL,NULL,'Python workspace schema-v1-repo.',NULL,'{"analysisProfile":"hybrid"}');
INSERT INTO "nodes" VALUES('cf_1b981bcd36e7ee36c45c848a','cf_1b981bcd36e7ee36c45c848a','file','alpha.py','alpha.py','alpha.py','sha256:4e6a84c520c734a2c909a63985d153645eb29fbc1999d15ee40d3ab0ed8f797e',1,4,0,0,'cws_6ff9d00b9f7896ea2c5ca4b5',NULL,NULL,'Python source file for module alpha.',NULL,'{"language":"python","module":"alpha"}');
INSERT INTO "nodes" VALUES('cm_b63fdc38065d0eae38344d84','cf_1b981bcd36e7ee36c45c848a','module','alpha','alpha','alpha.py','sha256:4e6a84c520c734a2c909a63985d153645eb29fbc1999d15ee40d3ab0ed8f797e',1,4,0,0,'cf_1b981bcd36e7ee36c45c848a',NULL,NULL,'Python module alpha.',NULL,'{"language":"python","module":"alpha"}');
INSERT INTO "nodes" VALUES('cs_203023b1b5285d68ed18abd2','cf_1b981bcd36e7ee36c45c848a','function','alpha.caller','caller','alpha.py','sha256:2823bde5414b1d0f7484e037d0d85049afbdcf5cf5e88e903e384465f04624f4',3,4,0,21,'cm_b63fdc38065d0eae38344d84','def caller()',NULL,'def caller() — Python function.',NULL,'{"decorators":[],"language":"python","module":"alpha"}');
INSERT INTO "nodes" VALUES('cf_ba30becbbbeda137e1a584ce','cf_ba30becbbbeda137e1a584ce','file','beta.py','beta.py','beta.py','sha256:05afea62ecf49c65d9049d2e6a63e3bcdf4708f4bfe779bfcaa1da842cceafbd',1,2,0,0,'cws_6ff9d00b9f7896ea2c5ca4b5',NULL,NULL,'Python source file for module beta.',NULL,'{"language":"python","module":"beta"}');
INSERT INTO "nodes" VALUES('cm_d7aaef63ba7f624ec4ce14ab','cf_ba30becbbbeda137e1a584ce','module','beta','beta','beta.py','sha256:05afea62ecf49c65d9049d2e6a63e3bcdf4708f4bfe779bfcaa1da842cceafbd',1,2,0,0,'cf_ba30becbbbeda137e1a584ce',NULL,NULL,'Python module beta.',NULL,'{"language":"python","module":"beta"}');
INSERT INTO "nodes" VALUES('cs_eec6a2b9c5385bd874667a60','cf_ba30becbbbeda137e1a584ce','function','beta.baseline','baseline','beta.py','sha256:c6cb81f5aab45963ea0ad977ab4e3bfcf1752111138e0946e432d57c50b1dc35',1,2,0,22,'cm_d7aaef63ba7f624ec4ce14ab','def baseline()',NULL,'def baseline() — Python function.',NULL,'{"decorators":[],"language":"python","module":"beta"}');
CREATE TABLE occurrences (
            occurrence_id TEXT PRIMARY KEY,
            file_id TEXT NOT NULL,
            source_node_id TEXT NOT NULL,
            role TEXT NOT NULL,
            text TEXT NOT NULL,
            start_line INTEGER NOT NULL,
            end_line INTEGER NOT NULL,
            start_column INTEGER,
            end_column INTEGER,
            metadata_json TEXT NOT NULL DEFAULT '{}',
            FOREIGN KEY(file_id) REFERENCES files(file_id) ON DELETE CASCADE
        );
INSERT INTO "occurrences" VALUES('co_426ad177a50583b0796f98a0','cf_1b981bcd36e7ee36c45c848a','cm_b63fdc38065d0eae38344d84','import','beta:baseline',1,1,0,25,'{"alias":"baseline","classification":"runtime","level":0,"module":"beta","name":"baseline","sourceDigest":"sha256:4e6a84c520c734a2c909a63985d153645eb29fbc1999d15ee40d3ab0ed8f797e","sourceLocator":"alpha.py"}');
INSERT INTO "occurrences" VALUES('co_5d7879cb9e6161967be22580','cf_1b981bcd36e7ee36c45c848a','cs_203023b1b5285d68ed18abd2','call','baseline',4,4,11,21,'{"class":null,"localTypes":{},"sourceDigest":"sha256:4e6a84c520c734a2c909a63985d153645eb29fbc1999d15ee40d3ab0ed8f797e","sourceLocator":"alpha.py","target":"baseline"}');
CREATE TABLE structural_edges (
            edge_id TEXT PRIMARY KEY,
            source_node_id TEXT NOT NULL,
            target_node_id TEXT NOT NULL,
            type TEXT NOT NULL,
            resolution TEXT NOT NULL,
            resolver TEXT NOT NULL,
            occurrence_id TEXT,
            file_id TEXT,
            start_line INTEGER,
            end_line INTEGER,
            start_column INTEGER,
            end_column INTEGER,
            evidence_hash TEXT,
            confidence REAL,
            metadata_json TEXT NOT NULL DEFAULT '{}'
        );
INSERT INTO "structural_edges" VALUES('ce_349ab2fbd7ff2c3e93c5fa45','cf_1b981bcd36e7ee36c45c848a','cm_b63fdc38065d0eae38344d84','defines','EXACT','python-ast-v1',NULL,'cf_1b981bcd36e7ee36c45c848a',1,4,0,0,'sha256:4e6a84c520c734a2c909a63985d153645eb29fbc1999d15ee40d3ab0ed8f797e',NULL,'{}');
INSERT INTO "structural_edges" VALUES('ce_533bf4980ce1d68b1352e10e','cm_b63fdc38065d0eae38344d84','cs_203023b1b5285d68ed18abd2','contains','EXACT','python-ast-v1',NULL,'cf_1b981bcd36e7ee36c45c848a',3,4,0,21,'sha256:4e6a84c520c734a2c909a63985d153645eb29fbc1999d15ee40d3ab0ed8f797e',NULL,'{}');
INSERT INTO "structural_edges" VALUES('ce_6bd6078e792713c4101cf2ce','cm_b63fdc38065d0eae38344d84','cs_203023b1b5285d68ed18abd2','defines','EXACT','python-ast-v1',NULL,'cf_1b981bcd36e7ee36c45c848a',3,4,0,21,'sha256:4e6a84c520c734a2c909a63985d153645eb29fbc1999d15ee40d3ab0ed8f797e',NULL,'{}');
INSERT INTO "structural_edges" VALUES('ce_5fd98235b779af67510591f3','cm_b63fdc38065d0eae38344d84','cs_203023b1b5285d68ed18abd2','exports','EXACT','python-ast-v1',NULL,'cf_1b981bcd36e7ee36c45c848a',3,4,0,21,'sha256:4e6a84c520c734a2c909a63985d153645eb29fbc1999d15ee40d3ab0ed8f797e',NULL,'{}');
INSERT INTO "structural_edges" VALUES('ce_70a09f37677e64e5bb1a6ae8','cf_ba30becbbbeda137e1a584ce','cm_d7aaef63ba7f624ec4ce14ab','defines','EXACT','python-ast-v1',NULL,'cf_ba30becbbbeda137e1a584ce',1,2,0,0,'sha256:05afea62ecf49c65d9049d2e6a63e3bcdf4708f4bfe779bfcaa1da842cceafbd',NULL,'{}');
INSERT INTO "structural_edges" VALUES('ce_e93267e2cc458ab6db6df9cb','cm_d7aaef63ba7f624ec4ce14ab','cs_eec6a2b9c5385bd874667a60','contains','EXACT','python-ast-v1',NULL,'cf_ba30becbbbeda137e1a584ce',1,2,0,22,'sha256:05afea62ecf49c65d9049d2e6a63e3bcdf4708f4bfe779bfcaa1da842cceafbd',NULL,'{}');
INSERT INTO "structural_edges" VALUES('ce_388f55d6f62467d5793a716a','cm_d7aaef63ba7f624ec4ce14ab','cs_eec6a2b9c5385bd874667a60','defines','EXACT','python-ast-v1',NULL,'cf_ba30becbbbeda137e1a584ce',1,2,0,22,'sha256:05afea62ecf49c65d9049d2e6a63e3bcdf4708f4bfe779bfcaa1da842cceafbd',NULL,'{}');
INSERT INTO "structural_edges" VALUES('ce_69642bdfe3cfb27848cc6e4f','cm_d7aaef63ba7f624ec4ce14ab','cs_eec6a2b9c5385bd874667a60','exports','EXACT','python-ast-v1',NULL,'cf_ba30becbbbeda137e1a584ce',1,2,0,22,'sha256:05afea62ecf49c65d9049d2e6a63e3bcdf4708f4bfe779bfcaa1da842cceafbd',NULL,'{}');
CREATE INDEX nodes_qualified_idx ON nodes(qualified_name);
CREATE INDEX nodes_display_idx ON nodes(display_name);
CREATE INDEX nodes_file_idx ON nodes(file_id);
CREATE INDEX nodes_parent_idx ON nodes(parent_id);
CREATE INDEX occurrences_file_idx ON occurrences(file_id);
CREATE INDEX occurrences_source_idx ON occurrences(source_node_id);
CREATE INDEX occurrences_role_idx ON occurrences(role);
CREATE INDEX structural_edges_file_idx ON structural_edges(file_id);
CREATE INDEX edges_source_idx ON edges(source_node_id, type);
CREATE INDEX edges_target_idx ON edges(target_node_id, type);
CREATE INDEX edges_type_idx ON edges(type, resolution);
CREATE INDEX edges_file_idx ON edges(file_id);
CREATE INDEX edges_occurrence_idx ON edges(occurrence_id);
CREATE INDEX blindspots_file_idx ON blindspots(file_id);
COMMIT;
