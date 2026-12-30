"use client";
/** The gate of the Web service. The frame of the list stands at once; what is behind it opens for the person who is signed in, and goes with them. */
import {useState, useSyncExternalStore} from "react";
import {SignedIn, useSignedIn} from "@/lib/web-account";
import CloudWorkspace from "./CloudWorkspace";
import {useDropped} from "./dropped";
import HomeScreen from "./HomeScreen";
import {Bar, Session} from "./Parts";
import styles from "./entry.module.css";

const nothing = () => () => undefined;
/** `list`: at this address the page shows the list, before any script has run. */
export default function CloudScreen({list = false}: {list?: boolean}) {
  const {account, error, retry} = useSignedIn(), [dropped, take] = useDropped();
  // Not yet in the exported page, which knows neither its address nor the person.
  const here = useSyncExternalStore(nothing, () => true, () => false);
  // When somebody goes, all that was theirs goes with them, and the screen begins anew.
  const [held, setHeld] = useState({account, gone: 0});
  if (held.account !== account) setHeld({account, gone: held.gone + (account ? 0 : 1)});
  return <SignedIn.Provider value={account}><Session>
    {here ? <CloudWorkspace key={held.gone} dropped={dropped} onFiles={take} unknown={error} onRetry={retry}/>
      : list ? <HomeScreen analyses={null} dropped={dropped} onFiles={take}/>
        : <div className={styles.page}><Bar/></div>}
  </Session></SignedIn.Provider>;
}
