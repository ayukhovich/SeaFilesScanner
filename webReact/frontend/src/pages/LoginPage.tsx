import { useState, type FormEvent } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { Card } from 'primereact/card';
import { InputText } from 'primereact/inputtext';
import { Password } from 'primereact/password';
import { Button } from 'primereact/button';
import { Notice } from '../components/PageState';
import { setToken } from '../api';
import { login } from '../generated/seafilesApi';
import styles from './LoginPage.module.css';

export default function LoginPage() {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const navigate = useNavigate();
  const loc = useLocation() as any;
  const from = loc.state?.from?.pathname || '/stats';

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError('');
    setLoading(true);
    try {
      const res = await login({ username, password });
      setToken((res.data as any)?.access_token || '');
      navigate(from, { replace: true });
    } catch (err: any) {
      setError(err?.message || 'Ошибка входа');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className={styles.wrap}>
      <Card title="webReact — вход" className={styles.card}>
        <form onSubmit={onSubmit} className="flex flex-column gap-3">
          <Notice text={error} />
          <span className="p-float-label">
            <InputText id="username" value={username} onChange={(e) => setUsername(e.target.value)} className="w-full" autoFocus />
            <label htmlFor="username">Логин</label>
          </span>
          <span className="p-float-label">
            <Password id="password" value={password} onChange={(e) => setPassword(e.target.value)} className="w-full" inputClassName="w-full" feedback={false} toggleMask />
            <label htmlFor="password">Пароль</label>
          </span>
          <Button type="submit" label="Войти" icon="pi pi-sign-in" loading={loading} />
          <small className="muted">React &lt;-&gt; python-service &lt;-&gt; REST core (Orval + TypeScript)</small>
        </form>
      </Card>
    </div>
  );
}
