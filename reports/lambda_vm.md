# 📊 Lambda VM (v0.3.1)

How to read this report:
- Table rows correspond to security regimes
- Table columns correspond to proof system components
- Cells show bits of security per component
- Proof size estimates are indicative (1 KiB = 1024 bytes)

## zkVM Overview

| Metric | Value | Relevant circuit | Notes |
| --- | --- | --- | --- |
| Final bits of security | **128 bits** | [base](#base) | Regime: JBR |
| Final proof size (worst case) | **291 KiB** | [final](#final) | |

## Circuits

- [base](#base)
- [level_1](#level_1)
- [level_2](#level_2)
- [final](#final)

## base

**Parameters:**
- Proof system: DEEP-ALI
- PCS: WHIR
- Hash size (bits): 256
- Field: Goldilocks³
- Iterations (M): 4
- Folding factors (k_i): [8, 4, 4, 4]
- Log inverse rates (explicit schedule): [1, 4, 5, 6, 6]
- Constraint degree: 3
- Batch size: 1
- Batching: Affine
- Queries per iteration: [229, 57, 46, 39]
- OOD samples per iteration: [1, 1, 1]
- Total grinding overhead log2: 20.0
- Number of constraints: 4294967296
- Lookup (logup): bus

**Proof Size:** 672 KiB (expected) / 681 KiB (worst case)

| regime | total | bus | ALI | DEEP | OOD(i=1) | OOD(i=2) | OOD(i=3) | Shift(i=1) | Shift(i=2) | Shift(i=3) | fin | fold(i=0,s=1) | fold(i=0,s=2) | fold(i=0,s=3) | fold(i=0,s=4) | fold(i=0,s=5) | fold(i=0,s=6) | fold(i=0,s=7) | fold(i=0,s=8) | fold(i=1,s=1) | fold(i=1,s=2) | fold(i=1,s=3) | fold(i=1,s=4) | fold(i=2,s=1) | fold(i=2,s=2) | fold(i=2,s=3) | fold(i=2,s=4) | fold(i=3,s=1) | fold(i=3,s=2) | fold(i=3,s=3) | fold(i=3,s=4) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| UDR | 56 | 136 | 159 | 160 | 171 | 175 | 179 | 113 | 70 | 61 | 56 | 164 | 165 | 166 | 167 | 168 | 169 | 170 | 171 | 169 | 170 | 171 | 172 | 172 | 173 | 174 | 175 | 175 | 176 | 177 | 178 |
| JBR | 128 | 136 | 152 | 152 | 153 | 156 | 159 | 130 | 130 | 131 | 133 | 128 | 129 | 130 | 131 | 132 | 133 | 134 | 135 | 136 | 137 | 138 | 139 | 140 | 141 | 142 | 143 | 144 | 145 | 146 | 147 |


## level_1

**Parameters:**
- Proof system: DEEP-ALI
- PCS: WHIR
- Hash size (bits): 256
- Field: Goldilocks³
- Iterations (M): 7
- Folding factors (k_i): [8, 4, 4, 4, 4, 4, 1]
- Log inverse rates (explicit schedule): [1, 4, 5, 6, 7, 8, 9, 9]
- Constraint degree: 3
- Batch size: 1
- Batching: Affine
- Queries per iteration: [229, 57, 46, 39, 33, 29, 26]
- OOD samples per iteration: [1, 1, 1, 1, 1, 1]
- Total grinding overhead log2: 20.81
- Number of constraints: 4294967296
- Lookup (logup): bus

**Proof Size:** 697 KiB (expected) / 709 KiB (worst case)

| regime | total | bus | ALI | DEEP | OOD(i=1) | OOD(i=2) | OOD(i=3) | OOD(i=4) | OOD(i=5) | OOD(i=6) | Shift(i=1) | Shift(i=2) | Shift(i=3) | Shift(i=4) | Shift(i=5) | Shift(i=6) | fin | fold(i=0,s=1) | fold(i=0,s=2) | fold(i=0,s=3) | fold(i=0,s=4) | fold(i=0,s=5) | fold(i=0,s=6) | fold(i=0,s=7) | fold(i=0,s=8) | fold(i=1,s=1) | fold(i=1,s=2) | fold(i=1,s=3) | fold(i=1,s=4) | fold(i=2,s=1) | fold(i=2,s=2) | fold(i=2,s=3) | fold(i=2,s=4) | fold(i=3,s=1) | fold(i=3,s=2) | fold(i=3,s=3) | fold(i=3,s=4) | fold(i=4,s=1) | fold(i=4,s=2) | fold(i=4,s=3) | fold(i=4,s=4) | fold(i=5,s=1) | fold(i=5,s=2) | fold(i=5,s=3) | fold(i=5,s=4) | fold(i=6,s=1) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| UDR | 43 | 142 | 159 | 160 | 171 | 175 | 179 | 183 | 187 | 191 | 113 | 70 | 61 | 56 | 50 | 46 | 43 | 164 | 165 | 166 | 167 | 168 | 169 | 170 | 171 | 169 | 170 | 171 | 172 | 172 | 173 | 174 | 175 | 175 | 176 | 177 | 178 | 178 | 179 | 180 | 181 | 181 | 181 | 182 | 183 | 183 |
| JBR | 128 | 142 | 152 | 152 | 153 | 156 | 159 | 162 | 165 | 168 | 130 | 130 | 131 | 133 | 131 | 131 | 132 | 128 | 129 | 130 | 131 | 132 | 133 | 134 | 135 | 136 | 137 | 138 | 139 | 140 | 141 | 142 | 143 | 144 | 145 | 146 | 147 | 147 | 148 | 149 | 150 | 151 | 152 | 153 | 154 | 155 |


## level_2

**Parameters:**
- Proof system: DEEP-ALI
- PCS: WHIR
- Hash size (bits): 256
- Field: Goldilocks³
- Iterations (M): 7
- Folding factors (k_i): [8, 4, 4, 4, 4, 4, 1]
- Log inverse rates (explicit schedule): [1, 4, 5, 6, 7, 8, 9, 9]
- Constraint degree: 3
- Batch size: 1
- Batching: Affine
- Queries per iteration: [229, 57, 46, 39, 33, 29, 26]
- OOD samples per iteration: [1, 1, 1, 1, 1, 1]
- Total grinding overhead log2: 20.81
- Number of constraints: 4294967296
- Lookup (logup): bus

**Proof Size:** 697 KiB (expected) / 709 KiB (worst case)

| regime | total | bus | ALI | DEEP | OOD(i=1) | OOD(i=2) | OOD(i=3) | OOD(i=4) | OOD(i=5) | OOD(i=6) | Shift(i=1) | Shift(i=2) | Shift(i=3) | Shift(i=4) | Shift(i=5) | Shift(i=6) | fin | fold(i=0,s=1) | fold(i=0,s=2) | fold(i=0,s=3) | fold(i=0,s=4) | fold(i=0,s=5) | fold(i=0,s=6) | fold(i=0,s=7) | fold(i=0,s=8) | fold(i=1,s=1) | fold(i=1,s=2) | fold(i=1,s=3) | fold(i=1,s=4) | fold(i=2,s=1) | fold(i=2,s=2) | fold(i=2,s=3) | fold(i=2,s=4) | fold(i=3,s=1) | fold(i=3,s=2) | fold(i=3,s=3) | fold(i=3,s=4) | fold(i=4,s=1) | fold(i=4,s=2) | fold(i=4,s=3) | fold(i=4,s=4) | fold(i=5,s=1) | fold(i=5,s=2) | fold(i=5,s=3) | fold(i=5,s=4) | fold(i=6,s=1) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| UDR | 43 | 142 | 159 | 160 | 171 | 175 | 179 | 183 | 187 | 191 | 113 | 70 | 61 | 56 | 50 | 46 | 43 | 164 | 165 | 166 | 167 | 168 | 169 | 170 | 171 | 169 | 170 | 171 | 172 | 172 | 173 | 174 | 175 | 175 | 176 | 177 | 178 | 178 | 179 | 180 | 181 | 181 | 181 | 182 | 183 | 183 |
| JBR | 128 | 142 | 152 | 152 | 153 | 156 | 159 | 162 | 165 | 168 | 130 | 130 | 131 | 133 | 131 | 131 | 132 | 128 | 129 | 130 | 131 | 132 | 133 | 134 | 135 | 136 | 137 | 138 | 139 | 140 | 141 | 142 | 143 | 144 | 145 | 146 | 147 | 147 | 148 | 149 | 150 | 151 | 152 | 153 | 154 | 155 |


## final

**Parameters:**
- Proof system: DEEP-ALI
- PCS: WHIR
- Hash size (bits): 256
- Field: Goldilocks³
- Iterations (M): 5
- Folding factors (k_i): [5, 4, 4, 4, 4]
- Log inverse rates (explicit schedule): [4, 6, 8, 10, 12, 12]
- Constraint degree: 3
- Batch size: 1
- Batching: Affine
- Queries per iteration: [57, 39, 29, 24, 20]
- OOD samples per iteration: [1, 1, 1, 1]
- Total grinding overhead log2: 20.32
- Out-of-domain evaluations sent: 5902
- Number of constraints: 4294967296
- Lookup (logup): bus

**Proof Size:** 287 KiB (expected) / 291 KiB (worst case)

| regime | total | bus | ALI | DEEP | OOD(i=1) | OOD(i=2) | OOD(i=3) | OOD(i=4) | Shift(i=1) | Shift(i=2) | Shift(i=3) | Shift(i=4) | fin | fold(i=0,s=1) | fold(i=0,s=2) | fold(i=0,s=3) | fold(i=0,s=4) | fold(i=0,s=5) | fold(i=1,s=1) | fold(i=1,s=2) | fold(i=1,s=3) | fold(i=1,s=4) | fold(i=2,s=1) | fold(i=2,s=2) | fold(i=2,s=3) | fold(i=2,s=4) | fold(i=3,s=1) | fold(i=3,s=2) | fold(i=3,s=3) | fold(i=3,s=4) | fold(i=4,s=1) | fold(i=4,s=2) | fold(i=4,s=3) | fold(i=4,s=4) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| UDR | 37 | 152 | 159 | 162 | 170 | 174 | 178 | 182 | 70 | 56 | 46 | 41 | 37 | 163 | 164 | 165 | 166 | 167 | 166 | 167 | 168 | 169 | 168 | 169 | 170 | 171 | 170 | 171 | 172 | 173 | 172 | 173 | 174 | 175 |
| JBR | 130 | 152 | 150 | 153 | 150 | 152 | 154 | 156 | 130 | 133 | 131 | 134 | 132 | 130 | 131 | 132 | 133 | 134 | 135 | 136 | 137 | 138 | 138 | 139 | 140 | 141 | 142 | 143 | 144 | 145 | 144 | 145 | 146 | 147 |

