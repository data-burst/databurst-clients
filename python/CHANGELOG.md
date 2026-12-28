# Changelog

`databurst-cli`: the Databurst SDK and the `databurst` command. semantic-release writes each version's section from
the conventional commits since the one before (see `docs/cli.md`). This package's version is separate from
`api_version`, the version of the API a client speaks.

## Unreleased

### Renamed

- The package is `databurst-cli` (was `databay-cli`), the command `databurst` (was `databay`) and the
  import `databurst_cli` (was `databay`). The SDK class is `Databurst` and every `Databay*` exception is
  `Databurst*`. There is no alias for any old name.
- The config and state folders are `databurst`, the keyring service is `databurst-cli`, the environment
  variables are `DATABURST_*` (`DATABURST_TOKEN`, `DATABURST_OUTPUT`, `DATABURST_CONFIG_DIR`,
  `DATABURST_STATE_DIR`, `DATABURST_NO_UPDATE_CHECK`), and the agent skill is `databurst`, installed
  to `.claude/skills/databurst` or `.agents/skills/databurst`.
- Nothing carries over from the `databay` CLI: sign in again with `databurst login`, and run
  `databurst skill install` again. The old `databay` skill folder is not removed.

<!-- version list -->

## v0.26.1 (2026-12-28)

### Bug Fixes

- **plugins**: Refine-the-graph names draft_graph_proposal, and is the current text
  ([`df53e99`](https://github.com/data-burst/databurst-clients/commit/df53e9926e434c5952747a8fec457ff7caf26d34))

- **plugins**: Renaming a dashboard and removing a card ask first
  ([`65a0159`](https://github.com/data-burst/databurst-clients/commit/65a01593bff6660c730e9d82583084a3b7516e27))


## v0.26.0 (2026-12-28)

### Bug Fixes

- **cli**: A followed count names no warehouse either
  ([`a7bbad5`](https://github.com/data-burst/databurst-clients/commit/a7bbad58ea929afeaed67d33d4b33e759af60370))

### Chores

- **contract**: Sync the contract from databay 6d2756f5a08b
  ([`8c54175`](https://github.com/data-burst/databurst-clients/commit/8c541756fda79425a9b67ad651fe1cebee8248a5))

- **contract**: Sync the contract from databay 75c723c09ad7
  ([`706eedb`](https://github.com/data-burst/databurst-clients/commit/706eedb57761c4ad86c92fe1d70420c402fdec82))

### Documentation

- A source's name is new in the whole organization, and what 0.26 asks of the server
  ([`1596edf`](https://github.com/data-burst/databurst-clients/commit/1596edf983799d34fc3f790e03623cf415615abc))

### Features

- **cli**: Sql takes no --db, and sharing, moving and managing warehouses are gone
  ([`dfedd27`](https://github.com/data-burst/databurst-clients/commit/dfedd27aa3db893fca888edd1d73657f08773997))

- **cli**: The project decides the warehouse, so no hand-written command takes --warehouse
  ([`2ca0c55`](https://github.com/data-burst/databurst-clients/commit/2ca0c55be46cb00e466d8cbf23c63d3742dedb89))


## v0.25.0 (2026-12-27)

### Chores

- **cli**: Rename the hand-written data hub words to warehouse
  ([`88a4cb5`](https://github.com/data-burst/databurst-clients/commit/88a4cb5093ba99468de530589f8527c358593ed4))

- **contract**: Name the managed warehouse a warehouse again
  ([`9c69b09`](https://github.com/data-burst/databurst-clients/commit/9c69b09877b8b6f0d1257be2f8ddce51dd332605))

### Features

- **cli**: Commands, flags, fields and error codes say warehouse instead of data hub
  ([`652a23e`](https://github.com/data-burst/databurst-clients/commit/652a23eb26c12f58d33fc91398ab01244794d328))


## v0.24.0 (2026-12-27)

### Chores

- **contract**: Sync the contract from databay 20737f254225
  ([`c3c4e17`](https://github.com/data-burst/databurst-clients/commit/c3c4e17988fd46ebcb9d804970aeb80878e31f26))

### Documentation

- **cli**: What a missing sentence of a study's findings does not say
  ([`303eeac`](https://github.com/data-burst/databurst-clients/commit/303eeac81b86a2aaaf16fdbbc3f8958bff40c35b))

### Features

- **cli**: A study says what its tests found
  ([`c32ee2a`](https://github.com/data-burst/databurst-clients/commit/c32ee2a498e2b6e86891967ab93506876fcea9ef))


## v0.23.0 (2026-12-27)

### Chores

- **contract**: Sync the contract from databay 128a9a2dfd5d
  ([`e684053`](https://github.com/data-burst/databurst-clients/commit/e684053053463940a3f5b33fd5ba96e27d26a999))

- **contract**: Sync the contract from databay 20d919664cbf
  ([`08cca6e`](https://github.com/data-burst/databurst-clients/commit/08cca6e77f136ea9d656c55e0795d19cae909d04))

### Features

- **cli**: A refused settle says which change to make first
  ([`f81dd39`](https://github.com/data-burst/databurst-clients/commit/f81dd39574c5e874791e0233f0056430de8c418f))

- **cli**: Sql reads the rows deleted in the source with --include-deleted
  ([`e14c9cc`](https://github.com/data-burst/databurst-clients/commit/e14c9cc50fcf42b86735397ba2332acdae8ce44d))


## v0.22.0 (2026-12-27)

### Chores

- **contract**: Sync the contract from databay 477a77031f65
  ([`d441e8b`](https://github.com/data-burst/databurst-clients/commit/d441e8b4b4194cb36ce55532fc6d4a3dfd712c3c))

### Documentation

- **sdk**: How a link names the column it holds
  ([`e357d7f`](https://github.com/data-burst/databurst-clients/commit/e357d7fc189613c0b22ed52cc9b6ef6b426b5381))

### Features

- **sdk**: The graph builder links by another column than the key
  ([`c0e510a`](https://github.com/data-burst/databurst-clients/commit/c0e510a2b2ff35cd8d36cb2d532c51fb9fdf71b1))


## v0.21.1 (2026-12-26)

### Bug Fixes

- **sdk**: The graph builder takes an item of the live graph out
  ([`9538282`](https://github.com/data-burst/databurst-clients/commit/953828249a5752ffcb5a5b1f229934c7d632ace1))


## v0.21.0 (2026-12-26)

### Bug Fixes

- **sdk**: The edit an error suggests names the project too
  ([`4f9afc4`](https://github.com/data-burst/databurst-clients/commit/4f9afc4ed420c6e4e938ecb01a228ea601a1bbff))

- **sdk**: The graph builder's errors name the next step
  ([`9771f61`](https://github.com/data-burst/databurst-clients/commit/9771f617af7fab439a562c32884bd78d3ac9213c))

### Chores

- **contract**: Sync the contract from databay 09e5fcbd68dd
  ([`e0caee4`](https://github.com/data-burst/databurst-clients/commit/e0caee4252d910757d3a7a3e95ed4306113e6b04))

- **contract**: Sync the contract from databay 9d733f87479d
  ([`f72f2c3`](https://github.com/data-burst/databurst-clients/commit/f72f2c3e1587242e504eb9b164b57ba6e995ddf6))

### Documentation

- **cli**: The errors reference without the builder's state
  ([`76b41bf`](https://github.com/data-burst/databurst-clients/commit/76b41bf6d740a6c6d16af983d89e582e0c527c52))

### Features

- **cli**: Drop the commands of the study that ran as a workflow
  ([`0a66a0a`](https://github.com/data-burst/databurst-clients/commit/0a66a0a8e60768a00f3b1f2e420083dcf4b1b25e))


## v0.20.0 (2026-12-26)

### Bug Fixes

- **cli**: A source of a proposal's edits is one of every item they change
  ([`d00897a`](https://github.com/data-burst/databurst-clients/commit/d00897a5eb496b8a31836c8f2f870e606089df7b))

- **cli**: The commands reference shows no generated flags of a command written by hand
  ([`d2a8182`](https://github.com/data-burst/databurst-clients/commit/d2a8182c1c2fff22b8d7da0f2d91be8d7a5eead4))

### Chores

- The commands reference of the synced contract
  ([`fcb54c0`](https://github.com/data-burst/databurst-clients/commit/fcb54c0cfbf5526c2b2b22a9ba18198852c67bc5))

- **contract**: Sync the contract from databay 0aa2d17e71e0
  ([`f6fd144`](https://github.com/data-burst/databurst-clients/commit/f6fd1445079a30409d7e1121ab92ad8c934feeb7))

### Documentation

- **cli**: How to take an item out of a proposal
  ([`e7bcd1e`](https://github.com/data-burst/databurst-clients/commit/e7bcd1eb7bb088ae1b36ad21105182ff7a56efc9))

- **cli**: The commands reference
  ([`898fb64`](https://github.com/data-burst/databurst-clients/commit/898fb64b75f2b5192ae7b6b5e7418971eabb6434))

- **cli**: The commands reference as the hand-written commands stand
  ([`4e664d9`](https://github.com/data-burst/databurst-clients/commit/4e664d98c21d0de98e2db4b5d664736bb8da29b8))

- **cli**: The commands reference without a command for the old start
  ([`e07b649`](https://github.com/data-burst/databurst-clients/commit/e07b64941d15e1eaaf54784fc1fe83e8624c3416))

- **cli**: The study's commands stand for the tools its skill names
  ([`b834bcb`](https://github.com/data-burst/databurst-clients/commit/b834bcbc72739287c20fb6a5942ad93d2de0f31b))

### Features

- Take an item out of a graph draft with `remove`, and settle a part with the answer a refusal hands
  back
  ([`64b8fee`](https://github.com/data-burst/databurst-clients/commit/64b8feecb9e967486fcccb817ac5a9a674347ec9))

- **cli**: `graph study` takes the place of `graph study-start` and of its own --request-id and
  --timeout
  ([`a7d4f3a`](https://github.com/data-burst/databurst-clients/commit/a7d4f3af1962e1fa8695aaae35aa2a7acb10ab5c))

- **cli**: Study your data from the terminal with your own agent
  ([`502a13c`](https://github.com/data-burst/databurst-clients/commit/502a13c42e813df9c49b81a93434c1bbc5606c3a))

- **cli**: Tell a count in the server's own sentences, and all that a refused settle hands back
  ([`97e8596`](https://github.com/data-burst/databurst-clients/commit/97e8596a4ef1049d151fc5f590d1943ad5ad170d))

### Testing

- **cli**: A count's sentences and all that a refused settle holds
  ([`bf953df`](https://github.com/data-burst/databurst-clients/commit/bf953df06bc45ae41bf62fe353c0ab786f57bdaf))

- **cli**: A settle's answer with the parts settled along
  ([`97e8bb7`](https://github.com/data-burst/databurst-clients/commit/97e8bb7b590159828b0d5a544e3943042245c73a))

- **cli**: An item taken out of a draft, and a refused settle's answer
  ([`691ea8c`](https://github.com/data-burst/databurst-clients/commit/691ea8ccf9c0c21095ec37e524f238441ab9fe85))

- **cli**: Example answers as the merged contract has them
  ([`4dc3e3c`](https://github.com/data-burst/databurst-clients/commit/4dc3e3c6ceb7f0452168d3298358c58a92bdc311))

- **cli**: Example answers with the fields the next contract adds
  ([`d58eb6c`](https://github.com/data-burst/databurst-clients/commit/d58eb6cb7857172caaaf23c46cfad468f5b5c3ba))

- **cli**: The source of all that is left in a proposal names no items
  ([`6624df6`](https://github.com/data-burst/databurst-clients/commit/6624df63fb19a7e41f2bde624d357a42ed735cd8))

- **cli**: What the review of the study's commands asks for
  ([`078d055`](https://github.com/data-burst/databurst-clients/commit/078d055210c3358a08250a0398b72ae539570803))


## v0.19.0 (2026-12-26)

### Chores

- **contract**: Sync the contract from databay 9e98cae73216
  ([`66b8351`](https://github.com/data-burst/databurst-clients/commit/66b8351a608d32b715bfdffbe218785899f3890a))

### Documentation

- **cli**: What a study's calls answer outside the web app
  ([`62da8c3`](https://github.com/data-burst/databurst-clients/commit/62da8c3c9dc6ec13dccf676f3d5548fb9cce41a6))

### Features

- **cli**: Tie a proposal to a part of your own study of the business graph
  ([`9953191`](https://github.com/data-burst/databurst-clients/commit/995319193814f45bd72763b7e310b3bfce643885))


## v0.18.0 (2026-12-25)

### Chores

- **contract**: Sync the contract from databay 4f596e6ab155
  ([`3dff548`](https://github.com/data-burst/databurst-clients/commit/3dff5480caee23ac41cf4229729cb0ba2c5524c4))

### Features

- **cli**: Test how records match before the business graph links them
  ([`c7af357`](https://github.com/data-burst/databurst-clients/commit/c7af357c4c4a6c849e623d9f939e7c282a32553d))

### Testing

- **cli**: A publish's example answer, and the version the match test needs
  ([`ca75a26`](https://github.com/data-burst/databurst-clients/commit/ca75a26cd0533ad02f5b4fe4c391b99bb8dbdb93))

- **cli**: The example answers hold what the server answers now
  ([`f2e6c65`](https://github.com/data-burst/databurst-clients/commit/f2e6c6561c649a32c978a04a1cf3d50bf899ca01))


## v0.17.0 (2026-12-23)

### Chores

- **contract**: Sync the contract from databay 722777528b3b
  ([`16f10ca`](https://github.com/data-burst/databurst-clients/commit/16f10ca5eaae68b7f0bd928a7ef4f073ba7388aa))

### Features

- **cli**: Read the business graph's items whole, and how to write each kind
  ([`6ba3cc9`](https://github.com/data-burst/databurst-clients/commit/6ba3cc9eb3aa5a75d91c9a89406f15010ba44bd5))

- **plugins**: A skill for correcting what a business word or number means
  ([`5b0fcbc`](https://github.com/data-burst/databurst-clients/commit/5b0fcbc9b0dc1be1362e15f492a15d44d9976268))


## v0.16.0 (2026-12-23)

### Chores

- **contract**: Sync the contract from databay 5b5baa9131b7
  ([`821b386`](https://github.com/data-burst/databurst-clients/commit/821b38645132191aa47350b61aab716ec3b38004))

### Features

- **cli**: Drop the commands of the business graph's old draft
  ([`84091fd`](https://github.com/data-burst/databurst-clients/commit/84091fdfc9c710690dff078f2e8fc66e0a34b4e1))


## v0.15.0 (2026-12-23)

### Chores

- **contract**: Sync the contract from databay 2adcdd9727ae
  ([`f6a107e`](https://github.com/data-burst/databurst-clients/commit/f6a107e1245f06378ed8ab20b40be95266227fca))

### Features

- **cli**: Graph study names the proposal it saved
  ([`5dee7ca`](https://github.com/data-burst/databurst-clients/commit/5dee7ca728714abd1aedd8b2b73582385b7f84e1))


## v0.14.0 (2026-12-23)

### Chores

- **contract**: Sync the contract from databay d54c8126aebf
  ([`e120936`](https://github.com/data-burst/databurst-clients/commit/e120936ed392ba386bf393bfc9b4bd5ddb8553d1))

### Features

- **cli**: Change the business graph with proposals
  ([`dd063c3`](https://github.com/data-burst/databurst-clients/commit/dd063c3f4b93d8a6564ab02cf467c4f14e0f98ff))

- **sdk**: Generate a list schema, a discriminator of several values, and a body field named file
  ([`50dd65e`](https://github.com/data-burst/databurst-clients/commit/50dd65eaec6b9714e016200d85a37e5b44d02dd9))


## v0.13.0 (2026-12-22)

### Bug Fixes

- **cli**: Graph study fails when nothing was saved, names its failure codes and waits for the agent
  budget
  ([`abfc256`](https://github.com/data-burst/databurst-clients/commit/abfc256885f10b4c1ed5448afcd01e35e59173cf))

- **cli**: Graph study says when its proposals were not approved, or may be saved in part
  ([`4083503`](https://github.com/data-burst/databurst-clients/commit/4083503dec3ad2308e78ba9489f1400707a05c23))

### Chores

- **contract**: Sync the contract from databay 270dcd1a30e8
  ([`0d35b54`](https://github.com/data-burst/databurst-clients/commit/0d35b542fcdc9fc879f6334f3c06fcad9790b104))

- **contract**: Sync the contract from databay 52231e134c7e
  ([`643fdf0`](https://github.com/data-burst/databurst-clients/commit/643fdf01bbb9feaeb49bc6e36c8df1c3e9762d9c))

- **contract**: Sync the contract from databay 9df5dac00f18
  ([`712a7bc`](https://github.com/data-burst/databurst-clients/commit/712a7bca601a4f3467e44fb09d8702e8f26a78e1))

- **contract**: Sync the contract from databay b3ec80a3d2b1
  ([`fbfde7b`](https://github.com/data-burst/databurst-clients/commit/fbfde7b02281e7373cb28ce37e6143a3022def62))

### Features

- **cli**: Graph study exits 5 when a study saved nothing, and follows it until what it left is
  known
  ([`d5159a4`](https://github.com/data-burst/databurst-clients/commit/d5159a41535534875b5e1821013210cd5e307b52))


## v0.12.0 (2026-12-22)

### Chores

- **contract**: Sync the contract from databay bbfbbecd7d76
  ([`bda14aa`](https://github.com/data-burst/databurst-clients/commit/bda14aa6b526e97a7d55ec81ec577658c00d53d3))

### Features

- **cli**: Graph lookup names a metric that is not built, with its reason
  ([`1e4b302`](https://github.com/data-burst/databurst-clients/commit/1e4b302da3ad48034438caff59d20464d27cc743))


## v0.11.0 (2026-12-21)

### Bug Fixes

- **cli**: Graph lookup prints definitions whole and says what it left out; the skill looks a word
  up first
  ([`ee90404`](https://github.com/data-burst/databurst-clients/commit/ee90404171ffb2c560ce7625e118a8a4a19cc759))

### Chores

- **contract**: Sync the contract from databay f5ac08f9c75f
  ([`2dce8a6`](https://github.com/data-burst/databurst-clients/commit/2dce8a677190e8c920390f641f6d19a7c9ee07bc))

### Features

- **cli**: Graph lookup takes the word as its argument; the graph builder writes metrics over
  several events
  ([`b97d69a`](https://github.com/data-burst/databurst-clients/commit/b97d69a9e32e15bfb8d65e9bfbecd32d7663ef4a))


## v0.10.0 (2026-12-21)

### Bug Fixes

- **cli**: The graph keeps study_run_id server-side; fixtures answer the contract's new fields
  ([`a1acd91`](https://github.com/data-burst/databurst-clients/commit/a1acd916e99c8266c9ff5daac914b6e4fa903a24))

### Features

- **cli**: Graph study-list, study-cancel, unstudied and the study's run commands, from the contract
  of databay 8d3a0191285e
  ([`0b0659d`](https://github.com/data-burst/databurst-clients/commit/0b0659d57eef6b4499a739c2eee2fb56a2926b1c))


## v0.9.0 (2026-12-20)

### Bug Fixes

- **cli**: Graph study leaves answering time out of its limit, resends a failed answer, names the
  start's retry
  ([`7d53aa3`](https://github.com/data-burst/databurst-clients/commit/7d53aa32494414c890c7dcbf67145f1b0f64aa40))

- **cli**: Graph study's lint
  ([`2768dd9`](https://github.com/data-burst/databurst-clients/commit/2768dd9e1d61fbd8f03e2a6e145a5ff227f3acff))

- **cli**: Graph study's tests run against a 1.1 server; the skill names the answer commands without
  arguments
  ([`faa4fd2`](https://github.com/data-burst/databurst-clients/commit/faa4fd2a5ba8a825255031586fcbb150803b6e27))

### Chores

- **contract**: Sync the contract from databay 67c36f52b894
  ([`736b405`](https://github.com/data-burst/databurst-clients/commit/736b405ecab0c02a196098f7cd927009f998f267))

- **contract**: Sync the contract from databay 86633834002a
  ([`3d551b5`](https://github.com/data-burst/databurst-clients/commit/3d551b592299dff9fd974377c59ef1b5b26522ba))

### Features

- **cli**: Databurst graph study starts the business graph study and follows it
  ([`bb50afd`](https://github.com/data-burst/databurst-clients/commit/bb50afd6b9b55f878dcbd103456aec8fd6bf1169))

### Testing

- **cli**: Graph study starts, follows, and answers the study's question in the terminal
  ([`8765739`](https://github.com/data-burst/databurst-clients/commit/87657397203fde5f882c95bbd82e174f402ae584))

- **cli**: Graph study's fake start answers workflow_id, as the synced contract requires
  ([`83a76f7`](https://github.com/data-burst/databurst-clients/commit/83a76f76f51fc2ff05a64082fe36b7f5489d68cd))

- **cli**: Graph study's prompt time, settled and resent answers, the start's retry, digits as own
  words
  ([`a26e176`](https://github.com/data-burst/databurst-clients/commit/a26e1764189f5bf931fc4e40e4450b51c68192a3))


## v0.8.0 (2026-12-19)

### Bug Fixes

- **sdk**: Refuse an unknown preview status, keep the started preview on a wait error, name a
  damaged state
  ([`030789b`](https://github.com/data-burst/databurst-clients/commit/030789b931d970b1a6edd15487221854949a3380))

- **sdk**: Regenerate the error reference for graph_state_mismatch's hint
  ([`18634ae`](https://github.com/data-burst/databurst-clients/commit/18634ae4f849073be4754a50310a299140beba01))

### Chores

- **contract**: Sync the contract from databay 08c1dd56e876
  ([`4f4263c`](https://github.com/data-burst/databurst-clients/commit/4f4263c40310f2f2ea396d143f3381b3f7a60582))

- **contract**: Sync the contract from databay 3da54b0eebb2
  ([`8041864`](https://github.com/data-burst/databurst-clients/commit/8041864a154ce3b55cf2f8f4999b331238b5474f))

- **contract**: Sync the contract from databay 78d0b4325888
  ([`f8430c6`](https://github.com/data-burst/databurst-clients/commit/f8430c6fb16b0e9c8194fd73b050bade3e0135d3))

### Documentation

- **sdk**: The graph builder's preview in steps and its state
  ([`f9a8f37`](https://github.com/data-burst/databurst-clients/commit/f9a8f3706894afb7e6272144558093e00572b6b6))

- **skill**: A condition routes every verdict its input gives; check a workflow before create or
  save
  ([`1d87cc3`](https://github.com/data-burst/databurst-clients/commit/1d87cc3cb453ef8ba1a3a7ba29e5d502bbdba2cb))

- **skill**: Save a workflow on its base version, the revision conflict, and sharing
  ([`d2b6e2b`](https://github.com/data-burst/databurst-clients/commit/d2b6e2b3f44acebc043efee863a445bf8704276a))

### Features

- **sdk**: Start and collect a graph preview in steps, and keep the builder's state
  ([`153931b`](https://github.com/data-burst/databurst-clients/commit/153931bb13f7a65908a93d2f0183ca2810e795b6))

### Testing

- The error context's api_version is the client's own, read from its spec
  ([`4309447`](https://github.com/data-burst/databurst-clients/commit/4309447642428fe2a53ee4005cb36dad28a75a6d))

- **sdk**: The graph builder's preview in steps and its state
  ([`3bbd8e0`](https://github.com/data-burst/databurst-clients/commit/3bbd8e09a32eb8bb94d00ccd3a97ea24dcaa2929))

- **sdk**: Unknown preview status, the wait error's answer and a damaged builder state
  ([`a220944`](https://github.com/data-burst/databurst-clients/commit/a2209449c7ce8c580a721e319f7543650601f991))


## v0.7.0 (2026-12-17)

### Features

- **plugins**: Draw-databurst-charts skill
  ([`b4963de`](https://github.com/data-burst/databurst-clients/commit/b4963dede044b9a0f8be2f60c1472fd0018c2afd))


## v0.6.2 (2026-12-17)

### Bug Fixes

- **plugins**: Databurst plugin homepage is the public site, add repository
  ([`34e9b24`](https://github.com/data-burst/databurst-clients/commit/34e9b245b5ddfc43b39c5260222246ed86e897d7))


## v0.6.1 (2026-12-17)

### Bug Fixes

- **plugin**: Move the Claude plugin icon to .claude-plugin/icon.png
  ([`c0baabb`](https://github.com/data-burst/databurst-clients/commit/c0baabb19fb142519bebe0ae9a0daeedec6fc102))

### Chores

- **contract**: Sync the contract from databay e62eaedf71c6
  ([`2fded6e`](https://github.com/data-burst/databurst-clients/commit/2fded6ea57b7be10f31bf271ff2bb5d7f32ad17b))

### Testing

- Fixtures for the synced contract: sql execute's column_types, and the released contract now
  present
  ([`cc9e494`](https://github.com/data-burst/databurst-clients/commit/cc9e494a0083da022a6ede53022e454126bcfab7))


## v0.6.0 (2026-12-17)

### Chores

- **contract**: Sync the contract from databay c7f3e7c8c88f
  ([`7798f57`](https://github.com/data-burst/databurst-clients/commit/7798f57fc0ba2bf609ddeae9d9af289ba002f2bd))

### Features

- **plugins**: The Databurst plugin for Claude
  ([`c2c3ab0`](https://github.com/data-burst/databurst-clients/commit/c2c3ab0621e63b1d4127d4698b6d9540f66668f8))


## v0.5.1 (2026-12-14)

### Bug Fixes

- **skill**: Say how a workflow node reads another node's output
  ([`52e4811`](https://github.com/data-burst/databurst-clients/commit/52e48111411c31337c0ed9e70ebb3d8c91257269))


## v0.5.0 (2026-12-14)

### Documentation

- **skill**: How to create and follow a workflow
  ([`848a4ae`](https://github.com/data-burst/databurst-clients/commit/848a4ae55cbe80e7171c0575d06f59176ce56492))

### Features

- **contract**: Sync the contract from databay cc25d15eea3d
  ([`14ef857`](https://github.com/data-burst/databurst-clients/commit/14ef857bdefd6c97db88b6a7568d803a4678eee9))


## v0.4.0 (2026-12-11)

### Bug Fixes

- **cli**: List a two-word hand-written command as present in commands.md
  ([`4979718`](https://github.com/data-burst/databurst-clients/commit/49797188dc3ece8d6306737e9a834395154589db))

- **cli**: Read the graph file as JSON values, write it atomically, refuse what JSON cannot carry
  ([`65a7a08`](https://github.com/data-burst/databurst-clients/commit/65a7a0871d6bf7aaf0913184de132d7893c78053))

- **cli**: Report a key that is not text before reading the graph document's constructs
  ([`3581762`](https://github.com/data-burst/databurst-clients/commit/3581762e7fc3bddc25aa21c30352a612e64f0703))

### Chores

- **contract**: Sync the contract from databay 9cc98b9fdb9e
  ([`f62c47c`](https://github.com/data-burst/databurst-clients/commit/f62c47c89863989309c2a873600dc7c5ccc00d93))

### Code Style

- **cli**: Keep the graph file module within the line length
  ([`a84104b`](https://github.com/data-burst/databurst-clients/commit/a84104b77d8c6cb8372fd74e2c9b5f726f6f1a46))

### Features

- **cli**: Graph pull, push and validate on a YAML file
  ([`f3cf694`](https://github.com/data-burst/databurst-clients/commit/f3cf6947e8701e10fe83aba7a69342e5ca23a277))

- **cli**: The graph file walkthrough and the skill's business graph section
  ([`839faae`](https://github.com/data-burst/databurst-clients/commit/839faaee6c546ae820800835a530b010dfb37e65))

### Refactoring

- **cli**: Check the graph file with the SDK builder's unknown_constructs
  ([`f65e03b`](https://github.com/data-burst/databurst-clients/commit/f65e03b52f113f84eb35cd0c0b8b287399e6ed33))

- **cli**: Check the graph file with the shared document_problems
  ([`cb4fdd2`](https://github.com/data-burst/databurst-clients/commit/cb4fdd2278b96adaf1bbd68fea08ff7d9f6ca752))

### Testing

- **cli**: Pin the graph file commands, the graph waits and a metric's 503
  ([`c6a8fee`](https://github.com/data-burst/databurst-clients/commit/c6a8feeff44f74cc1b71b1b927c098bbf2f1b0c4))

- **cli**: Pin the shared check's problems for force, data_hub, coerced and missing fields in a
  graph file
  ([`11c62aa`](https://github.com/data-burst/databurst-clients/commit/11c62aa735505d84f0339ac93995487a0a957d99))

- **cli**: Write line separators in the graph file tests as escapes
  ([`250b28f`](https://github.com/data-burst/databurst-clients/commit/250b28fab0184fda56b3b0473de2641eebc8a4c2))


## v0.3.0 (2026-12-11)

### Bug Fixes

- **sdk**: Add graph items once, check documents strictly, guard stale checks
  ([`d4a2ad1`](https://github.com/data-burst/databurst-clients/commit/d4a2ad1bf248dbb7e92e1e799bc492fd238022d3))

### Features

- **sdk**: Write the business graph with GraphBuilder
  ([`b52e165`](https://github.com/data-burst/databurst-clients/commit/b52e165b78d7a2c99a66d339bdb6ba1d6975a536))


## v0.2.0 (2026-12-11)

### Features

- **contract**: Sync the contract from databay 04002a7dbe19
  ([`67cdbd9`](https://github.com/data-burst/databurst-clients/commit/67cdbd9da263e5e33c2e73cf0580f3e5621eb1cf))

### Testing

- Expect the suspended organization's hint
  ([`b9e7ff7`](https://github.com/data-burst/databurst-clients/commit/b9e7ff7250ca529df888b166e3a3effc57720fcc))


## v0.1.3 (2026-12-11)

### Bug Fixes

- **sdk**: Show org_disabled when a suspended org is refused as org_required
  ([`3a7af5c`](https://github.com/data-burst/databurst-clients/commit/3a7af5cfa152c4119d478c31cff5dc562426f966))

### Chores

- **cli**: Rename the hand-written warehouse words to data hub
  ([`e193917`](https://github.com/data-burst/databurst-clients/commit/e19391782354d8c11766ea8353360ceb05846af5))

- **contract**: Sync the contract from databay 05b43eab5a72
  ([`d1d4114`](https://github.com/data-burst/databurst-clients/commit/d1d411407250f19c863cb0f278055fadba0861ab))

- **contract**: Sync the contract from databay 0b970abf23db
  ([`25207a4`](https://github.com/data-burst/databurst-clients/commit/25207a4b5a9c7f41bd76bfd16d1bc9ab3a74b735))

- **contract**: Sync the contract from databay 0c227e895990
  ([`0f2ef42`](https://github.com/data-burst/databurst-clients/commit/0f2ef4203a9f2446916d89f7426ed23ba2ac5094))

- **contract**: Sync the contract from databay 4c6e18ae8d85
  ([`e1f2bbd`](https://github.com/data-burst/databurst-clients/commit/e1f2bbd428042ae137b5c19513edfb3638073ce7))

- **contract**: Sync the contract from databay 785ec89055b2
  ([`1eedef9`](https://github.com/data-burst/databurst-clients/commit/1eedef9905a1eea988e68d810cd4d32f2a6cd17c))

- **contract**: Sync the contract from databay 7cdeaf1be144
  ([`3027d4f`](https://github.com/data-burst/databurst-clients/commit/3027d4f2fb90fdb4ec88e2f0b7cd4bb28d3d1f06))

- **rename**: Ship the client as databurst-cli with the databurst command
  ([`86f2fb2`](https://github.com/data-burst/databurst-clients/commit/86f2fb20c37f391ae74f02d7452df09e421a3755))

### Testing

- Answer read_mode and grain_dimensions in the fixtures, and create a ClickHouse source
  ([`316efb3`](https://github.com/data-burst/databurst-clients/commit/316efb35fff79917e04ea01b10353fa0c0000edd))

- Cover the new source types and drop the removed db create
  ([`1bbd492`](https://github.com/data-burst/databurst-clients/commit/1bbd492d511da9e133bfc650528fd4635a8dd24c))


## v0.1.2 (2026-11-14)

### Bug Fixes

- **tests**: Compare against the package version, not 0.1.0
  ([`2f62c27`](https://github.com/data-burst/databay-clients/commit/2f62c271f2a7cecf17183561ff7c199290531ef9))

### Continuous Integration

- **release**: Stage the stamped files instead of listing them as assets
  ([`cf690a9`](https://github.com/data-burst/databay-clients/commit/cf690a914430b8ea0ab0445aca273b6b22c6a0e6))


## v0.1.1 (2026-11-14)

### Bug Fixes

- **readme**: Install databay-cli from PyPI
  ([`2f1bdd9`](https://github.com/data-burst/databay-clients/commit/2f1bdd972036d2930a434dba1cfccf96f5d69f0f))

### Continuous Integration

- **release**: Attach no files to the GitHub release
  ([`6b0d8b4`](https://github.com/data-burst/databay-clients/commit/6b0d8b4d0596642a7c767ef1b02a61c6ab667d07))


## v0.1.0 (2026-11-13)

- Initial Release

## What the first release holds

### Added

- First release of the SDK and the `databay` command: sign in, projects, sources, pipes, warehouses,
  SQL queries and dashboards, generated from the Databay client contract.
- The agent skill, installed with `databay skill install`.
- `databay org list` and `databay org switch <organization>`: choose the active organization, which the
  server stores and every token names; switching refreshes the token and clears the active project.
- `databay login --org <organization>`; without it, a person in several organizations with none active
  is asked on a terminal, and gets `org_choice_required` when the CLI cannot ask.
- `databay status` reports `needs_org_choice`.
- `databay schema-change state [--pipe-uuid] [--state]`: each pipe with an unfinished schema change,
  worst first; `databay schema-change pending --status` picks the event statuses to list.
- `databay metrics list`, `databay metrics describe <metric>` and `databay metrics query <metric>` with
  `--by`, `--grain`, `--last` or `--from`/`--to`, `--where member=value` (also `!=`, `>`, `>=`, `<`, `<=`),
  `--order member[:desc]`, `--limit`, `--warehouse`, `--model-version`, `--explain` and `--dry-run`; a query sends
  `X-Databay-Caller: cli`, or `agent` with `--caller agent`, which the agent skill passes on every query.
  `databay warehouse-access-role get-metrics|set-metrics` read and set a role's
  metric grants. The agent skill teaches list, describe, query and explain, and labels a `databay sql`
  fallback `answer_path: raw_sql`.
- `databay metric-models push|validate|publish|show-draft|show-published|list|import-dbt`: a project's own
  metric model, which the agent skill teaches (validate, push, publish, import from dbt).
  `databay project-privilege list|grant|revoke`: a member's privileges in a project.
- `databay metric-models metric-list|metric-add|metric-update|metric-remove|set-breakdowns|changes`: edit one
  metric or one table's breakdowns on the draft's `--revision` (`draft_changed` when it moved), and see what a
  publish changes; `publish --revision` publishes the draft that was checked. `databay project my-access` shows
  the caller's role and privileges. Dashboard cards take metric specs (`spec_version` 2).
- `databay api-key-project bi-connection <key_id> <project_id>`: where a BI tool signs in with an API key.
- The agent skill teaches the metric form commands, metric cards and connecting a BI tool.
- On a terminal, an error answered with a 5xx prints its `trace_id`.
- Dashboards follow the server's cards model: a card belongs to the project (`dashboards-card`), is put
  on dashboards with `dashboards-placement`, and a dashboard takes `--refresh-interval-s`;
  `dashboards-home` reads or sets the project's Overview dashboard and pins cards to it.
