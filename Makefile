#
# Makefile to generate specifications
#

.PHONY: clean all avro mandatory_targets json yaml csv ddsidl tests binary protobuf ttl s2dm s2dm-modular ocf c overlays id jsonschema
.PHONY: ledger-seed ledger-seed-check

all: clean mandatory_targets optional_targets

# All mandatory targets that shall be built and pass on each pull request for
# vehicle-signal-specification or vss-tools
mandatory_targets: clean apigear avro binary compose csv datatypes ddsidl go id json json-noexpand jsonschema overlays plantuml samm s2dm s2dm-modular yaml

# Additional targets that shall be built by travis, but where it is not mandatory
# that the builds shall pass.
# This is typically intended for less maintainted tools that are allowed to break
# from time to time
# Can be run from e.g. travis with "make -k optional_targets || true" to continue
# even if errors occur and not do not halt travis build if errors occur
optional_targets: clean protobuf

TOOLSDIR?=./vss-tools
VSS_VERSION ?= 0.0
COMMON_ARGS=-u ./spec/units.yaml --strict
COMMON_VSPEC_ARG=-s ./spec/VehicleSignalSpecification.vspec
COMMON_DATATYPES_ARG=-t ./spec/VehicleDataTypes.vspec

# Identity ledger, see ledger/README.md
LEDGER_BUILD_DIR := ledger-build
LEDGER_SEED_TAG := v6.1
LEDGER_SEED_BUILD := $(LEDGER_BUILD_DIR)/seed
LEDGER_CONFIG = --model-metadata ledger/metadata.yaml --breaking-aspects ledger/breaking-aspects.yaml
export PYTHONUTF8 := 1


# Exporters

datatypes:
	vspec export json ${COMMON_ARGS} ${COMMON_VSPEC_ARG} ${COMMON_DATATYPES_ARG} -o vss_with_datatypes.json

apigear:
	vspec export apigear ${COMMON_ARGS} ${COMMON_VSPEC_ARG} --output-dir apigear
	cd apigear && tar -czvf ../vss_apigear.tar.gz * && cd ..

avro:
	vspec export avro ${COMMON_ARGS} ${COMMON_VSPEC_ARG} ${COMMON_DATATYPES_ARG} -o avro --namespace xxx

binary:
	vspec export binary ${COMMON_ARGS} ${COMMON_VSPEC_ARG} -o vss.binary

compose:
	vspec compose --vspec spec/VehicleSignalSpecification.vspec --units spec/units.yaml --quantities spec/quantities.yaml -o compose
	cd compose && tar -czvf ../vss_compose.tar.gz * && cd ..

csv:
	vspec export csv ${COMMON_ARGS} ${COMMON_VSPEC_ARG} -o vss.csv

ddsidl:
	vspec export ddsidl ${COMMON_ARGS} ${COMMON_VSPEC_ARG} -o vss.idl

go:
	vspec export go ${COMMON_ARGS} ${COMMON_VSPEC_ARG} -o vss.go

id:
	vspec export id ${COMMON_ARGS} ${COMMON_VSPEC_ARG} -o vss.vspec

json:
	vspec export json ${COMMON_ARGS} ${COMMON_VSPEC_ARG} -o vss.json

json-noexpand:
	vspec export json ${COMMON_ARGS} --no-expand ${COMMON_VSPEC_ARG} -o vss_noexpand.json

jsonschema:
	vspec export jsonschema ${COMMON_ARGS} ${COMMON_VSPEC_ARG} -o vss.jsonschema

# Mints the initial ledger from the seed release: compose -> first-run diff -> modl sync.
ledger-seed:
	rm -rf $(LEDGER_SEED_BUILD)
	mkdir -p $(LEDGER_SEED_BUILD)/source
	git archive $(LEDGER_SEED_TAG) spec | tar -x -C $(LEDGER_SEED_BUILD)/source
	vspec compose --strict \
		--vspec $(LEDGER_SEED_BUILD)/source/spec/VehicleSignalSpecification.vspec \
		--units $(LEDGER_SEED_BUILD)/source/spec/units.yaml \
		--quantities $(LEDGER_SEED_BUILD)/source/spec/quantities.yaml \
		--types $(LEDGER_SEED_BUILD)/source/spec/VehicleDataTypes.vspec \
		--output-dir $(LEDGER_SEED_BUILD)/snapshot
	vspec diff --current $(LEDGER_SEED_BUILD)/snapshot --output $(LEDGER_SEED_BUILD)/diff.json
	modl sync --strict --ledger-dir $(LEDGER_SEED_BUILD)/ledger $(LEDGER_CONFIG) \
		--diff-report $(LEDGER_SEED_BUILD)/diff.json

# The seed is not committed, so every build must mint exactly the same seed: mint twice and compare.
ledger-seed-check: ledger-seed
	rm -rf $(LEDGER_SEED_BUILD)-first
	mv $(LEDGER_SEED_BUILD) $(LEDGER_SEED_BUILD)-first
	$(MAKE) ledger-seed
	diff -r $(LEDGER_SEED_BUILD)-first/ledger $(LEDGER_SEED_BUILD)/ledger
	diff -r $(LEDGER_SEED_BUILD)-first/snapshot $(LEDGER_SEED_BUILD)/snapshot

plantuml:
	vspec export plantuml ${COMMON_ARGS} ${COMMON_VSPEC_ARG} -o vss.puml

protobuf:
	vspec export protobuf ${COMMON_ARGS} ${COMMON_VSPEC_ARG} -o vss.proto

samm:
	vspec export samm ${COMMON_ARGS} ${COMMON_VSPEC_ARG} --target-folder samm
	cd samm && tar -czvf ../vss_samm.tar.gz * && cd ..

s2dm:
	vspec export s2dm ${COMMON_ARGS} ${COMMON_VSPEC_ARG} -o graphql
	cd graphql && tar -czvf ../vss_graphql.tar.gz * && cd ..

s2dm-modular:
	vspec export s2dm ${COMMON_ARGS} ${COMMON_VSPEC_ARG} --modular -o graphql_modular
	cd graphql_modular && tar -czvf ../vss_graphql_modular.tar.gz * && cd ..

yaml:
	vspec export yaml ${COMMON_ARGS} ${COMMON_VSPEC_ARG} -o vss.yaml

# Other

format:
	npx prettier --write spec --parser yaml

# Verifies that supported overlay combinations are syntactically correct.
overlays:
	vspec export json ${COMMON_ARGS} -l overlays/profiles/motorbike.vspec ${COMMON_VSPEC_ARG} -o vss_motorbike.json
	vspec export json ${COMMON_ARGS} -l overlays/extensions/dual_wiper_systems.vspec ${COMMON_VSPEC_ARG} -o vss_dualwiper.json
	vspec export json ${COMMON_ARGS} -l overlays/extensions/OBD.vspec ${COMMON_VSPEC_ARG} -o vss_obd.json

clean:
	rm -f vss.*
	rm -f vss_with_datatypes.json
	rm -rf apigear
	rm -rf compose
	rm -rf samm
	rm -rf graphql
	rm -rf graphql_modular
	rm -rf $(LEDGER_BUILD_DIR)
